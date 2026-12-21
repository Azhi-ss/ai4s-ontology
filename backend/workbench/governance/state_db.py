"""SQLite WAL governance state store for proposals, gap_states, and review_events (ADR 0005)."""

from __future__ import annotations

import json
import sqlite3
import uuid
from pathlib import Path
from typing import Any

from workbench.actor import ActorContext
from workbench.governance.snapshot_store import utc_now_iso
from workbench.meta_schema.models import ChangeProposal
from workbench.qa_engine.fts_index import ensure_fts_table


def get_sqlite_path(data_dir: Path) -> Path:
    """Return path to the SQLite state database inside .workbench/."""
    return data_dir / ".workbench" / "state.sqlite3"


def get_db_connection(sqlite_path: Path) -> sqlite3.Connection:
    """Open a SQLite connection configured with WAL mode and row factory."""
    sqlite_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(sqlite_path), timeout=30.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    return conn


def _ensure_column(conn: sqlite3.Connection, table: str, column: str, ddl_type: str) -> None:
    cols = {row[1] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}
    if column not in cols:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {ddl_type}")


def init_sqlite_db(data_dir: Path) -> Path:
    """Create SQLite WAL governance tables (and FTS5 index schema) if they do not exist."""
    sqlite_path = get_sqlite_path(data_dir)
    with get_db_connection(sqlite_path) as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                user_id TEXT PRIMARY KEY,
                username TEXT NOT NULL UNIQUE,
                display_name TEXT NOT NULL,
                role TEXT NOT NULL DEFAULT 'member',
                password_hash TEXT NOT NULL,
                is_active INTEGER NOT NULL DEFAULT 1,
                token_version INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_users_username
                ON users (username);

            CREATE TABLE IF NOT EXISTS proposals (
                proposal_id TEXT PRIMARY KEY,
                domain_id TEXT NOT NULL,
                baseline_version TEXT NOT NULL,
                target_code TEXT,
                stage TEXT,
                module_id TEXT,
                gap_id TEXT,
                title TEXT NOT NULL,
                rationale TEXT NOT NULL,
                proposed_change_json TEXT NOT NULL DEFAULT '{}',
                status TEXT NOT NULL DEFAULT 'open',
                proposed_by TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                review_comment TEXT NOT NULL DEFAULT ''
            );

            CREATE INDEX IF NOT EXISTS idx_proposals_domain
                ON proposals (domain_id, created_at DESC);

            CREATE TABLE IF NOT EXISTS gap_states (
                domain_id TEXT NOT NULL,
                gap_id TEXT NOT NULL,
                gap_type TEXT NOT NULL DEFAULT 'owner_registered',
                stage TEXT,
                module_id TEXT,
                target_code TEXT,
                target_name TEXT NOT NULL DEFAULT '',
                summary TEXT NOT NULL DEFAULT '',
                evidence_detail TEXT NOT NULL DEFAULT '',
                confirmation_state TEXT NOT NULL DEFAULT 'unconfirmed',
                linked_proposal_id TEXT,
                updated_by TEXT NOT NULL DEFAULT '',
                updated_at TEXT NOT NULL DEFAULT '',
                PRIMARY KEY (domain_id, gap_id)
            );

            CREATE TABLE IF NOT EXISTS review_events (
                event_id TEXT PRIMARY KEY,
                domain_id TEXT NOT NULL,
                entity_type TEXT NOT NULL,
                entity_id TEXT NOT NULL,
                action TEXT NOT NULL,
                actor_name TEXT NOT NULL,
                actor_email TEXT NOT NULL,
                comment TEXT NOT NULL DEFAULT '',
                payload_json TEXT NOT NULL DEFAULT '{}',
                created_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_review_events_domain
                ON review_events (domain_id, created_at DESC);
            """
        )
        _ensure_column(conn, "users", "token_version", "INTEGER NOT NULL DEFAULT 1")
        _ensure_column(conn, "proposals", "module_id", "TEXT")
        _ensure_column(conn, "gap_states", "module_id", "TEXT")
        ensure_fts_table(conn)
    return sqlite_path


def list_proposals(data_dir: Path, domain_id: str) -> list[ChangeProposal]:
    """Return all ChangeProposals for a domain from SQLite."""
    sqlite_path = init_sqlite_db(data_dir)
    with get_db_connection(sqlite_path) as conn:
        rows = conn.execute(
            "SELECT * FROM proposals WHERE domain_id = ? ORDER BY created_at DESC",
            (domain_id,),
        ).fetchall()
    return [
        ChangeProposal(
            proposal_id=row["proposal_id"],
            domain_id=row["domain_id"],
            baseline_version=row["baseline_version"],
            target_code=row["target_code"],
            stage=row["stage"],
            module_id=row["module_id"] if "module_id" in row.keys() else None,
            gap_id=row["gap_id"],
            title=row["title"],
            rationale=row["rationale"],
            proposed_change=json.loads(row["proposed_change_json"] or "{}"),
            status=row["status"],
            proposed_by=row["proposed_by"],
            created_at=row["created_at"],
            review_comment=row["review_comment"],
        )
        for row in rows
    ]


def create_proposal(
    data_dir: Path, proposal: ChangeProposal, actor: ActorContext
) -> ChangeProposal:
    """Persist a new ChangeProposal and record an audit event."""
    sqlite_path = init_sqlite_db(data_dir)
    created_at = proposal.created_at or utc_now_iso()
    proposed_by = proposal.proposed_by or actor.name
    stored = proposal.model_copy(
        update={"created_at": created_at, "proposed_by": proposed_by}
    )
    with get_db_connection(sqlite_path) as conn:
        conn.execute(
            """
            INSERT INTO proposals (
                proposal_id, domain_id, baseline_version, target_code, stage, module_id, gap_id,
                title, rationale, proposed_change_json, status, proposed_by, created_at, review_comment
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                stored.proposal_id,
                stored.domain_id,
                stored.baseline_version,
                stored.target_code,
                stored.stage,
                stored.module_id,
                stored.gap_id,
                stored.title,
                stored.rationale,
                json.dumps(stored.proposed_change, ensure_ascii=False),
                stored.status,
                stored.proposed_by,
                stored.created_at,
                stored.review_comment,
            ),
        )
        if stored.gap_id:
            existing = conn.execute(
                "SELECT 1 FROM gap_states WHERE domain_id = ? AND gap_id = ?",
                (stored.domain_id, stored.gap_id),
            ).fetchone()
            if existing:
                conn.execute(
                    """
                    UPDATE gap_states
                    SET confirmation_state = 'linked_proposal',
                        linked_proposal_id = ?,
                        updated_by = ?,
                        updated_at = ?
                    WHERE domain_id = ? AND gap_id = ?
                    """,
                    (
                        stored.proposal_id,
                        actor.name,
                        created_at,
                        stored.domain_id,
                        stored.gap_id,
                    ),
                )
            else:
                conn.execute(
                    """
                    INSERT INTO gap_states (
                        domain_id, gap_id, gap_type, stage, module_id, target_code, target_name,
                        summary, evidence_detail, confirmation_state, linked_proposal_id,
                        updated_by, updated_at
                    ) VALUES (?, ?, 'pending_expert_review', ?, ?, ?, '', ?, '', 'linked_proposal', ?, ?, ?)
                    """,
                    (
                        stored.domain_id,
                        stored.gap_id,
                        stored.stage,
                        stored.module_id,
                        stored.target_code,
                        stored.title,
                        stored.proposal_id,
                        actor.name,
                        created_at,
                    ),
                )
    append_review_event(
        data_dir,
        domain_id=stored.domain_id,
        entity_type="proposal",
        entity_id=stored.proposal_id,
        action="created",
        actor=actor,
        comment=stored.title,
    )
    return stored


def update_proposal(
    data_dir: Path,
    domain_id: str,
    proposal_id: str,
    status: str | None = None,
    review_comment: str | None = None,
    actor: ActorContext | None = None,
    *,
    replace_review_comment: bool = False,
) -> ChangeProposal:
    """Update a ChangeProposal's status or review comment."""
    sqlite_path = init_sqlite_db(data_dir)
    with get_db_connection(sqlite_path) as conn:
        row = conn.execute(
            "SELECT * FROM proposals WHERE domain_id = ? AND proposal_id = ?",
            (domain_id, proposal_id),
        ).fetchone()
        if row is None:
            raise FileNotFoundError(f"Proposal {proposal_id!r} not found in {domain_id!r}")
        next_status = status or row["status"]
        next_comment = (
            review_comment
            if (replace_review_comment or review_comment is not None)
            else row["review_comment"]
        )
        conn.execute(
            "UPDATE proposals SET status = ?, review_comment = ? WHERE domain_id = ? AND proposal_id = ?",
            (next_status, next_comment, domain_id, proposal_id),
        )
    if actor is not None:
        append_review_event(
            data_dir,
            domain_id=domain_id,
            entity_type="proposal",
            entity_id=proposal_id,
            action=f"status:{next_status}",
            actor=actor,
            comment=next_comment,
        )
    for item in list_proposals(data_dir, domain_id):
        if item.proposal_id == proposal_id:
            return item
    raise FileNotFoundError(f"Proposal {proposal_id!r} not found after update")


def list_gap_states(data_dir: Path, domain_id: str) -> dict[str, dict[str, Any]]:
    """Return SQLite gap_states keyed by gap_id."""
    sqlite_path = init_sqlite_db(data_dir)
    with get_db_connection(sqlite_path) as conn:
        rows = conn.execute(
            "SELECT * FROM gap_states WHERE domain_id = ?",
            (domain_id,),
        ).fetchall()
    return {row["gap_id"]: dict(row) for row in rows}


def upsert_gap_state(
    data_dir: Path,
    domain_id: str,
    gap_id: str,
    updates: dict[str, Any],
    actor: ActorContext,
) -> dict[str, Any]:
    """Insert or update a gap state record in SQLite."""
    sqlite_path = init_sqlite_db(data_dir)
    now = utc_now_iso()
    with get_db_connection(sqlite_path) as conn:
        row = conn.execute(
            "SELECT * FROM gap_states WHERE domain_id = ? AND gap_id = ?",
            (domain_id, gap_id),
        ).fetchone()
        existing = dict(row) if row else {}
        merged = {
            "domain_id": domain_id,
            "gap_id": gap_id,
            "gap_type": updates.get("gap_type") or existing.get("gap_type") or "owner_registered",
            "stage": updates.get("stage", existing.get("stage")),
            "module_id": updates.get("module_id", existing.get("module_id")),
            "target_code": updates.get("target_code", existing.get("target_code")),
            "target_name": updates.get("target_name", existing.get("target_name", "")),
            "summary": updates.get("summary", existing.get("summary", "")),
            "evidence_detail": updates.get("evidence_detail", existing.get("evidence_detail", "")),
            "confirmation_state": updates.get(
                "confirmation_state", existing.get("confirmation_state", "unconfirmed")
            ),
            "linked_proposal_id": updates.get(
                "linked_proposal_id", existing.get("linked_proposal_id")
            ),
            "updated_by": actor.name,
            "updated_at": now,
        }
        conn.execute(
            """
            INSERT INTO gap_states (
                domain_id, gap_id, gap_type, stage, module_id, target_code, target_name,
                summary, evidence_detail, confirmation_state, linked_proposal_id,
                updated_by, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(domain_id, gap_id) DO UPDATE SET
                gap_type = excluded.gap_type,
                stage = excluded.stage,
                module_id = excluded.module_id,
                target_code = excluded.target_code,
                target_name = excluded.target_name,
                summary = excluded.summary,
                evidence_detail = excluded.evidence_detail,
                confirmation_state = excluded.confirmation_state,
                linked_proposal_id = excluded.linked_proposal_id,
                updated_by = excluded.updated_by,
                updated_at = excluded.updated_at
            """,
            (
                merged["domain_id"],
                merged["gap_id"],
                merged["gap_type"],
                merged["stage"],
                merged["module_id"],
                merged["target_code"],
                merged["target_name"],
                merged["summary"],
                merged["evidence_detail"],
                merged["confirmation_state"],
                merged["linked_proposal_id"],
                merged["updated_by"],
                merged["updated_at"],
            ),
        )
    append_review_event(
        data_dir,
        domain_id=domain_id,
        entity_type="gap",
        entity_id=gap_id,
        action=f"state:{merged['confirmation_state']}",
        actor=actor,
        comment=merged.get("summary", ""),
    )
    return merged


def append_review_event(
    data_dir: Path,
    domain_id: str,
    entity_type: str,
    entity_id: str,
    action: str,
    actor: ActorContext,
    comment: str = "",
    payload: dict[str, Any] | None = None,
) -> str:
    """Append an immutable audit event into SQLite review_events."""
    sqlite_path = init_sqlite_db(data_dir)
    event_id = f"evt-{uuid.uuid4().hex[:12]}"
    created_at = utc_now_iso()
    with get_db_connection(sqlite_path) as conn:
        conn.execute(
            """
            INSERT INTO review_events (
                event_id, domain_id, entity_type, entity_id, action,
                actor_name, actor_email, comment, payload_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                event_id,
                domain_id,
                entity_type,
                entity_id,
                action,
                actor.name,
                actor.email,
                comment,
                json.dumps(payload or {}, ensure_ascii=False),
                created_at,
            ),
        )
    return event_id


def list_review_events(data_dir: Path, domain_id: str) -> list[dict[str, Any]]:
    """Return review events for a domain ordered newest-first."""
    sqlite_path = init_sqlite_db(data_dir)
    with get_db_connection(sqlite_path) as conn:
        rows = conn.execute(
            "SELECT * FROM review_events WHERE domain_id = ? ORDER BY created_at DESC",
            (domain_id,),
        ).fetchall()
    return [
        {
            "event_id": row["event_id"],
            "domain_id": row["domain_id"],
            "entity_type": row["entity_type"],
            "entity_id": row["entity_id"],
            "action": row["action"],
            "actor_name": row["actor_name"],
            "actor_email": row["actor_email"],
            "comment": row["comment"],
            "payload": json.loads(row["payload_json"] or "{}"),
            "created_at": row["created_at"],
        }
        for row in rows
    ]
