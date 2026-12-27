"""SQLite WAL persistence and isolated workspace directory helpers for multi-turn ontology-building sessions."""

from __future__ import annotations

import json
from pathlib import Path
import re
import shutil
from typing import Any
import uuid

from workbench.governance.snapshot_store import utc_now_iso
from workbench.governance.state_db import get_db_connection, init_sqlite_db
from workbench.meta_schema.atlas_v1 import normalize_module_ids, validate_module_id
from workbench.extraction.module_boundary import format_module_session_title

_SESSION_ID_RE = re.compile(r"^bld_[A-Za-z0-9_-]{4,56}$")

DEFAULT_METRICS: dict[str, Any] = {
    "turns": 0,
    "bash_calls": 0,
    "input_tokens": 0,
    "cached_tokens": 0,
    "cache_hit_rate_pct": 0.0,
    "output_tokens": 0,
    "elapsed_sec": 0.0,
    "cost_usd": 0.0,
    "model": "",
}


def validate_extraction_session_id(session_id: str) -> str:
    """Validate an ontology-building session ID (`bld_*`) against path traversal."""
    cleaned = (session_id or "").strip()
    if not _SESSION_ID_RE.fullmatch(cleaned):
        raise ValueError(f"非法建本体会话 ID：{session_id!r}")
    return cleaned


def is_extraction_session_id(session_id: str | None) -> bool:
    """Return True if `session_id` matches the `bld_*` ontology-building session namespace."""
    return bool(session_id and _SESSION_ID_RE.fullmatch(session_id.strip()))


def extraction_sessions_root(data_dir: Path) -> Path:
    root = data_dir.resolve() / ".workbench" / "extraction_sessions"
    root.mkdir(parents=True, exist_ok=True)
    return root


def get_extraction_session_root_dir(data_dir: Path, session_id: str) -> Path:
    sid = validate_extraction_session_id(session_id)
    return extraction_sessions_root(data_dir) / sid


def get_extraction_session_dirs(data_dir: Path, session_id: str) -> dict[str, Path]:
    """Return and ensure the isolated FreeHand sandbox dir, host vault dir, audit dir, and calltrace dir."""
    base = get_extraction_session_root_dir(data_dir, session_id)
    session_dir = base / "session"
    host_vault_dir = base / "host_vault"
    audit_dir = base / "bridge_audit"
    trace_dir = base / "calltrace"
    for d in (
        session_dir,
        session_dir / "baseline",
        session_dir / "papers",
        session_dir / "sources",
        session_dir / "uploads",
        host_vault_dir,
        host_vault_dir / "papers",
        host_vault_dir / "sources",
        host_vault_dir / "raw_fetched",
        audit_dir,
        trace_dir,
    ):
        d.mkdir(parents=True, exist_ok=True)
    return {
        "base": base,
        "session_dir": session_dir,
        "host_vault_dir": host_vault_dir,
        "audit_dir": audit_dir,
        "trace_dir": trace_dir,
    }


def ensure_extraction_session_tables(data_dir: Path) -> Path:
    """Ensure `extraction_sessions` and `extraction_session_messages` tables exist in `.workbench/state.sqlite3`."""
    sqlite_path = init_sqlite_db(data_dir)
    with get_db_connection(sqlite_path) as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS extraction_sessions (
                session_id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                is_default_title INTEGER NOT NULL DEFAULT 1,
                pinned INTEGER NOT NULL DEFAULT 0,
                mode TEXT NOT NULL DEFAULT 'incremental',
                target_locked INTEGER NOT NULL DEFAULT 0,
                target_module_id TEXT NOT NULL DEFAULT '',
                target_module_ids_json TEXT NOT NULL DEFAULT '[]',
                domain_id TEXT NOT NULL DEFAULT '',
                domain_name TEXT NOT NULL DEFAULT '',
                baseline_version TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'idle',
                stage TEXT NOT NULL DEFAULT 'idle',
                stage_label TEXT NOT NULL DEFAULT '待输入议题',
                topic_summary TEXT NOT NULL DEFAULT '',
                scope_boundary TEXT NOT NULL DEFAULT '',
                candidate_papers_json TEXT NOT NULL DEFAULT '[]',
                materials_json TEXT NOT NULL DEFAULT '[]',
                private_draft_json TEXT,
                excluded_codes_json TEXT NOT NULL DEFAULT '[]',
                submitted_draft_id TEXT,
                submitted_at TEXT,
                metrics_json TEXT NOT NULL DEFAULT '{}',
                last_error TEXT,
                created_by TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_extraction_sessions_updated
                ON extraction_sessions (updated_at DESC);

            CREATE INDEX IF NOT EXISTS idx_extraction_sessions_domain
                ON extraction_sessions (domain_id, updated_at DESC);

            CREATE TABLE IF NOT EXISTS extraction_session_messages (
                message_id TEXT PRIMARY KEY,
                session_id TEXT NOT NULL,
                seq INTEGER NOT NULL,
                role TEXT NOT NULL,
                turn_kind TEXT NOT NULL DEFAULT 'user',
                content TEXT NOT NULL,
                candidate_papers_json TEXT,
                attachments_json TEXT,
                progress_logs_json TEXT,
                metrics_json TEXT,
                draft_summary_json TEXT,
                created_at TEXT NOT NULL,
                FOREIGN KEY (session_id) REFERENCES extraction_sessions(session_id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_extraction_session_messages_seq
                ON extraction_session_messages (session_id, seq ASC);
            """
        )
        cols = {
            str(r["name"])
            for r in conn.execute("PRAGMA table_info(extraction_sessions)").fetchall()
        }
        if "target_module_id" not in cols:
            conn.execute(
                "ALTER TABLE extraction_sessions ADD COLUMN target_module_id TEXT NOT NULL DEFAULT ''"
            )
        if "target_module_ids_json" not in cols:
            conn.execute(
                "ALTER TABLE extraction_sessions ADD COLUMN target_module_ids_json TEXT NOT NULL DEFAULT '[]'"
            )
        if "pinned" not in cols:
            conn.execute(
                "ALTER TABLE extraction_sessions ADD COLUMN pinned INTEGER NOT NULL DEFAULT 0"
            )
    return sqlite_path


def _loads_or(raw: str | None, fallback: Any) -> Any:
    if not raw:
        return fallback
    try:
        return json.loads(raw)
    except Exception:  # noqa: BLE001
        return fallback


def _deserialize_message_row(row: Any) -> dict[str, Any]:
    return {
        "message_id": str(row["message_id"]),
        "session_id": str(row["session_id"]),
        "seq": int(row["seq"]),
        "role": str(row["role"]),
        "turn_kind": str(row["turn_kind"]),
        "content": str(row["content"]),
        "candidate_papers": _loads_or(row["candidate_papers_json"], None),
        "attachments": _loads_or(row["attachments_json"], []),
        "progress_logs": _loads_or(row["progress_logs_json"], []),
        "metrics": _loads_or(row["metrics_json"], None),
        "draft_summary": _loads_or(row["draft_summary_json"], None),
        "created_at": str(row["created_at"]),
    }


def _deserialize_session_row(row: Any, *, include_private_draft: bool) -> dict[str, Any]:
    candidates = _loads_or(row["candidate_papers_json"], [])
    materials = _loads_or(row["materials_json"], [])
    private_draft = _loads_or(row["private_draft_json"], None)
    excluded_codes = _loads_or(row["excluded_codes_json"], [])
    metrics = {**DEFAULT_METRICS, **(_loads_or(row["metrics_json"], {}) or {})}

    added_count = 0
    has_draft = False
    if isinstance(private_draft, dict) and private_draft.get("draft"):
        has_draft = True
        added_count = int(private_draft.get("added_count") or 0)

    raw_mod_id = str(row["target_module_id"] or "") if "target_module_id" in row.keys() else ""
    raw_mod_ids = (
        _loads_or(row["target_module_ids_json"], [])
        if "target_module_ids_json" in row.keys()
        else []
    )
    resolved_mod_ids = normalize_module_ids(raw_mod_ids, raw_mod_id)
    resolved_mod_id = resolved_mod_ids[0] if resolved_mod_ids else validate_module_id(raw_mod_id)

    out: dict[str, Any] = {
        "session_id": str(row["session_id"]),
        "title": str(row["title"]),
        "is_default_title": bool(row["is_default_title"]),
        "pinned": bool(row["pinned"]) if "pinned" in row.keys() else False,
        "mode": str(row["mode"]),
        "target_locked": bool(row["target_locked"]),
        "target_module_id": resolved_mod_id,
        "target_module_ids": resolved_mod_ids,
        "domain_id": str(row["domain_id"]),
        "domain_name": str(row["domain_name"]),
        "baseline_version": str(row["baseline_version"]),
        "status": str(row["status"]),
        "stage": str(row["stage"]),
        "stage_label": str(row["stage_label"]),
        "topic_summary": str(row["topic_summary"]),
        "scope_boundary": str(row["scope_boundary"]),
        "candidate_papers_count": len(candidates) if isinstance(candidates, list) else 0,
        "materials_count": len(materials) if isinstance(materials, list) else 0,
        "has_private_draft": has_draft,
        "added_terms_count": added_count,
        "excluded_codes": excluded_codes if isinstance(excluded_codes, list) else [],
        "submitted_draft_id": row["submitted_draft_id"],
        "submitted_at": row["submitted_at"],
        "metrics": metrics,
        "last_error": row["last_error"],
        "created_by": str(row["created_by"]),
        "created_at": str(row["created_at"]),
        "updated_at": str(row["updated_at"]),
    }
    if include_private_draft:
        out["candidate_papers"] = candidates if isinstance(candidates, list) else []
        out["materials"] = materials if isinstance(materials, list) else []
        out["private_draft"] = private_draft
    return out


def create_extraction_session_record(
    data_dir: Path,
    *,
    mode: str = "incremental",
    domain_id: str = "",
    domain_name: str = "",
    baseline_version: str = "",
    title: str | None = None,
    created_by: str = "",
    session_id: str | None = None,
    target_locked: bool = False,
    target_module_id: str = "",
    target_module_ids: list[str] | None = None,
) -> dict[str, Any]:
    """Create a new multi-turn ontology-building session in SQLite and initialize its isolated directory."""
    sqlite_path = ensure_extraction_session_tables(data_dir)
    sid = validate_extraction_session_id(session_id or f"bld_{uuid.uuid4().hex[:12]}")
    clean_module_ids = normalize_module_ids(target_module_ids, target_module_id)
    clean_module_id = clean_module_ids[0] if clean_module_ids else validate_module_id(target_module_id)
    clean_title = (title or "").strip()
    is_default = not bool(clean_title)
    if not clean_title:
        clean_title = format_module_session_title(
            domain_name or domain_id,
            mode,
            clean_module_id,
            target_module_ids=clean_module_ids,
        )
    now = utc_now_iso()

    dirs = get_extraction_session_dirs(data_dir, sid)
    notes_path = dirs["session_dir"] / "notes.md"
    if not notes_path.exists():
        notes_path.write_text("# Ontology Modeling Notes\n\n", encoding="utf-8")

    with get_db_connection(sqlite_path) as conn:
        conn.execute(
            """
            INSERT INTO extraction_sessions (
                session_id, title, is_default_title, mode, target_locked, target_module_id, target_module_ids_json,
                domain_id, domain_name, baseline_version, status, stage, stage_label,
                topic_summary, scope_boundary, candidate_papers_json, materials_json,
                private_draft_json, excluded_codes_json, submitted_draft_id, submitted_at,
                metrics_json, last_error, created_by, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'idle', 'idle', '待输入议题', '', '', '[]', '[]', NULL, '[]', NULL, NULL, ?, NULL, ?, ?, ?)
            """,
            (
                sid,
                clean_title,
                1 if is_default else 0,
                mode,
                1 if target_locked else 0,
                clean_module_id,
                json.dumps(clean_module_ids, ensure_ascii=False),
                domain_id,
                domain_name,
                baseline_version,
                json.dumps(DEFAULT_METRICS, ensure_ascii=False),
                created_by,
                now,
                now,
            ),
        )
    return get_extraction_session_record(data_dir, sid)


def list_extraction_session_records(
    data_dir: Path,
    *,
    domain_id: str | None = None,
    limit: int = 50,
) -> list[dict[str, Any]]:
    """List multi-turn ontology-building sessions ordered by `updated_at DESC`."""
    sqlite_path = ensure_extraction_session_tables(data_dir)
    with get_db_connection(sqlite_path) as conn:
        if domain_id and domain_id.strip():
            rows = conn.execute(
                """
                SELECT s.*,
                       (SELECT COUNT(*) FROM extraction_session_messages m WHERE m.session_id = s.session_id) AS message_count
                FROM extraction_sessions s
                WHERE s.domain_id = ?
                ORDER BY s.pinned DESC, s.updated_at DESC
                LIMIT ?
                """,
                (domain_id.strip(), max(1, min(limit, 200))),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT s.*,
                       (SELECT COUNT(*) FROM extraction_session_messages m WHERE m.session_id = s.session_id) AS message_count
                FROM extraction_sessions s
                ORDER BY s.pinned DESC, s.updated_at DESC
                LIMIT ?
                """,
                (max(1, min(limit, 200)),),
            ).fetchall()

    result: list[dict[str, Any]] = []
    for row in rows:
        item = _deserialize_session_row(row, include_private_draft=False)
        item["message_count"] = int(row["message_count"] or 0)
        result.append(item)
    return result


def get_extraction_session_record(
    data_dir: Path,
    session_id: str,
    *,
    include_messages: bool = True,
) -> dict[str, Any]:
    """Fetch full detail of an ontology-building session including private draft and message history."""
    sid = validate_extraction_session_id(session_id)
    sqlite_path = ensure_extraction_session_tables(data_dir)
    with get_db_connection(sqlite_path) as conn:
        row = conn.execute(
            "SELECT * FROM extraction_sessions WHERE session_id = ?",
            (sid,),
        ).fetchone()
        if row is None:
            raise FileNotFoundError(f"未找到建本体会话：{sid}")
        msg_rows = (
            conn.execute(
                "SELECT * FROM extraction_session_messages WHERE session_id = ? ORDER BY seq ASC",
                (sid,),
            ).fetchall()
            if include_messages
            else []
        )
        msg_count_row = (
            None
            if include_messages
            else conn.execute(
                "SELECT COUNT(*) AS cnt FROM extraction_session_messages WHERE session_id = ?",
                (sid,),
            ).fetchone()
        )

    out = _deserialize_session_row(row, include_private_draft=True)
    if include_messages:
        msgs = [_deserialize_message_row(r) for r in msg_rows]
        out["messages"] = msgs
        out["message_count"] = len(msgs)
    else:
        out["message_count"] = int(msg_count_row["cnt"] if msg_count_row else 0)
    return out


def update_extraction_session_record(
    data_dir: Path,
    session_id: str,
    updates: dict[str, Any],
) -> dict[str, Any]:
    """Atomically update selected columns of an `extraction_sessions` row."""
    sid = validate_extraction_session_id(session_id)
    sqlite_path = ensure_extraction_session_tables(data_dir)
    now = utc_now_iso()

    scalar_cols = {
        "title",
        "mode",
        "target_module_id",
        "domain_id",
        "domain_name",
        "baseline_version",
        "status",
        "stage",
        "stage_label",
        "topic_summary",
        "scope_boundary",
        "submitted_draft_id",
        "submitted_at",
        "last_error",
    }
    bool_cols = {"is_default_title", "target_locked", "pinned"}
    json_cols = {
        "target_module_ids": "target_module_ids_json",
        "candidate_papers": "candidate_papers_json",
        "materials": "materials_json",
        "private_draft": "private_draft_json",
        "excluded_codes": "excluded_codes_json",
        "metrics": "metrics_json",
    }

    sets: list[str] = ["updated_at = ?"]
    params: list[Any] = [updates.get("updated_at") or now]

    normalized_updates = dict(updates)
    if "target_module_ids" in normalized_updates:
        clean_mids = normalize_module_ids(normalized_updates.get("target_module_ids"))
        normalized_updates["target_module_ids"] = clean_mids
        normalized_updates["target_module_id"] = clean_mids[0] if clean_mids else ""
    elif "target_module_id" in normalized_updates:
        clean_mid = validate_module_id(normalized_updates.get("target_module_id"))
        normalized_updates["target_module_id"] = clean_mid
        normalized_updates["target_module_ids"] = [clean_mid] if clean_mid else []

    for key, val in normalized_updates.items():
        if key == "updated_at":
            continue
        if key in scalar_cols:
            sets.append(f"{key} = ?")
            params.append(validate_module_id(val) if key == "target_module_id" else val)
        elif key in bool_cols:
            sets.append(f"{key} = ?")
            params.append(1 if val else 0)
        elif key in json_cols:
            col = json_cols[key]
            sets.append(f"{col} = ?")
            params.append(None if val is None else json.dumps(val, ensure_ascii=False))

    params.append(sid)
    with get_db_connection(sqlite_path) as conn:
        cur = conn.execute(
            f"UPDATE extraction_sessions SET {', '.join(sets)} WHERE session_id = ?",
            tuple(params),
        )
        if cur.rowcount == 0:
            raise FileNotFoundError(f"未找到建本体会话：{sid}")

    return get_extraction_session_record(data_dir, sid)


def append_extraction_session_message(
    data_dir: Path,
    session_id: str,
    *,
    role: str,
    turn_kind: str,
    content: str,
    candidate_papers: list[dict[str, Any]] | None = None,
    attachments: list[dict[str, Any]] | None = None,
    progress_logs: list[str] | None = None,
    metrics: dict[str, Any] | None = None,
    draft_summary: dict[str, Any] | None = None,
    message_id: str | None = None,
) -> dict[str, Any]:
    """Append an ordered user or assistant turn message to `extraction_session_messages`."""
    sid = validate_extraction_session_id(session_id)
    sqlite_path = ensure_extraction_session_tables(data_dir)
    mid = message_id or f"emsg_{uuid.uuid4().hex[:12]}"
    now = utc_now_iso()

    with get_db_connection(sqlite_path) as conn:
        sess_row = conn.execute(
            "SELECT 1 FROM extraction_sessions WHERE session_id = ?",
            (sid,),
        ).fetchone()
        if sess_row is None:
            raise FileNotFoundError(f"未找到建本体会话：{sid}")

        seq_row = conn.execute(
            "SELECT COALESCE(MAX(seq), 0) + 1 AS next_seq FROM extraction_session_messages WHERE session_id = ?",
            (sid,),
        ).fetchone()
        seq = int(seq_row["next_seq"] if seq_row else 1)

        conn.execute(
            """
            INSERT INTO extraction_session_messages (
                message_id, session_id, seq, role, turn_kind, content,
                candidate_papers_json, attachments_json, progress_logs_json,
                metrics_json, draft_summary_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                mid,
                sid,
                seq,
                role,
                turn_kind,
                content,
                None if candidate_papers is None else json.dumps(candidate_papers, ensure_ascii=False),
                json.dumps(attachments or [], ensure_ascii=False),
                json.dumps(progress_logs or [], ensure_ascii=False),
                None if metrics is None else json.dumps(metrics, ensure_ascii=False),
                None if draft_summary is None else json.dumps(draft_summary, ensure_ascii=False),
                now,
            ),
        )
        conn.execute(
            "UPDATE extraction_sessions SET updated_at = ? WHERE session_id = ?",
            (now, sid),
        )
        inserted = conn.execute(
            "SELECT * FROM extraction_session_messages WHERE message_id = ?",
            (mid,),
        ).fetchone()
    return _deserialize_message_row(inserted)


def update_extraction_session_message_logs(
    data_dir: Path,
    session_id: str,
    message_id: str,
    progress_logs: list[str],
) -> dict[str, Any] | None:
    """Update `progress_logs_json` on an existing session message (e.g. backfilling real logs on stop)."""
    sid = validate_extraction_session_id(session_id)
    sqlite_path = ensure_extraction_session_tables(data_dir)
    now = utc_now_iso()
    with get_db_connection(sqlite_path) as conn:
        conn.execute(
            """
            UPDATE extraction_session_messages
            SET progress_logs_json = ?
            WHERE message_id = ? AND session_id = ?
            """,
            (json.dumps(progress_logs, ensure_ascii=False), message_id, sid),
        )
        conn.execute(
            "UPDATE extraction_sessions SET updated_at = ? WHERE session_id = ?",
            (now, sid),
        )
        row = conn.execute(
            "SELECT * FROM extraction_session_messages WHERE message_id = ? AND session_id = ?",
            (message_id, sid),
        ).fetchone()
    return _deserialize_message_row(row) if row is not None else None


def delete_extraction_session_record(data_dir: Path, session_id: str) -> None:
    """Delete a multi-turn ontology-building session from SQLite and securely purge its workspace directory."""
    sid = validate_extraction_session_id(session_id)
    sqlite_path = ensure_extraction_session_tables(data_dir)
    with get_db_connection(sqlite_path) as conn:
        conn.execute(
            "DELETE FROM extraction_session_messages WHERE session_id = ?",
            (sid,),
        )
        cur = conn.execute(
            "DELETE FROM extraction_sessions WHERE session_id = ?",
            (sid,),
        )
        if cur.rowcount == 0:
            raise FileNotFoundError(f"未找到建本体会话：{sid}")
    sessions_root = extraction_sessions_root(data_dir).resolve()
    root_dir = get_extraction_session_root_dir(data_dir, sid).resolve()
    root_dir.relative_to(sessions_root)
    if root_dir == sessions_root:
        raise ValueError("拒绝删除建本体会话根目录")
    if root_dir.exists():
        shutil.rmtree(root_dir)
