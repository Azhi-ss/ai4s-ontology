"""File snapshot persistence and SQLite WAL + FTS5 index store (ADR 0005, 0009)."""

from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from workbench.actor import ActorContext
from workbench.meta_schema.models import (
    ChangeProposal,
    GateReport,
    MaturityCell,
    OntologyBundle,
    OntologyPatch,
    ProcessStageId,
    StageMappingSpec,
    TopicDraftBundle,
)

STAGES: tuple[ProcessStageId, ...] = ("recipe", "process", "characterize", "quality")


def utc_now_iso() -> str:
    """Return an ISO-8601 UTC timestamp string."""
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _validate_segment(value: str, label: str) -> str:
    if not value or "/" in value or "\\" in value or value in {".", ".."} or ".." in value:
        raise ValueError(f"Invalid {label}: {value!r}")
    return value


def domain_dir(data_dir: Path, domain_id: str) -> Path:
    """Return path to domains/<domain_id> safely."""
    return data_dir / "domains" / _validate_segment(domain_id, "domain_id")


def release_dir(data_dir: Path, domain_id: str, version: str) -> Path:
    """Return path to domains/<domain_id>/releases/<version> safely."""
    return domain_dir(data_dir, domain_id) / "releases" / _validate_segment(version, "version")


def draft_dir(data_dir: Path, domain_id: str, draft_id: str) -> Path:
    """Return path to domains/<domain_id>/drafts/<draft_id> safely."""
    return domain_dir(data_dir, domain_id) / "drafts" / _validate_segment(draft_id, "draft_id")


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


def init_sqlite_db(data_dir: Path) -> Path:
    """Create SQLite WAL tables and FTS5 trigram index if they do not exist."""
    sqlite_path = get_sqlite_path(data_dir)
    with get_db_connection(sqlite_path) as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS proposals (
                proposal_id TEXT PRIMARY KEY,
                domain_id TEXT NOT NULL,
                baseline_version TEXT NOT NULL,
                target_code TEXT,
                stage TEXT,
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

            CREATE VIRTUAL TABLE IF NOT EXISTS fts_terms USING fts5(
                domain_id UNINDEXED,
                version UNINDEXED,
                kind UNINDEXED,
                code,
                name,
                definition,
                module,
                why_needed,
                source_note,
                evidence_text,
                units_or_datatype,
                tokenize='trigram'
            );
            """
        )
    return sqlite_path


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(path.suffix + ".tmp")
    tmp_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    tmp_path.replace(path)


def _write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(path.suffix + ".tmp")
    tmp_path.write_text(text, encoding="utf-8")
    tmp_path.replace(path)


def read_registry(data_dir: Path) -> dict[str, Any]:
    """Read registry.json or return an empty structure if absent."""
    reg_path = data_dir / "registry.json"
    if not reg_path.exists():
        return {"domains": [], "updated_at": ""}
    return json.loads(reg_path.read_text(encoding="utf-8"))


def write_registry(data_dir: Path, registry: dict[str, Any]) -> None:
    """Persist registry.json atomically."""
    _write_json(data_dir / "registry.json", registry)


def read_domain_meta(data_dir: Path, domain_id: str) -> dict[str, Any]:
    """Read domains/<domain_id>/domain.json."""
    path = domain_dir(data_dir, domain_id) / "domain.json"
    if not path.exists():
        raise FileNotFoundError(f"Domain metadata not found for {domain_id!r}")
    return json.loads(path.read_text(encoding="utf-8"))


def write_domain_meta(data_dir: Path, domain_id: str, meta: dict[str, Any]) -> None:
    """Write domains/<domain_id>/domain.json."""
    _write_json(domain_dir(data_dir, domain_id) / "domain.json", meta)


def list_release_versions(data_dir: Path, domain_id: str) -> list[str]:
    """Return available release versions for a domain."""
    releases_root = domain_dir(data_dir, domain_id) / "releases"
    if not releases_root.exists():
        return []
    versions: list[str] = []
    for entry in sorted(releases_root.iterdir()):
        if entry.is_dir() and (entry / "bundle.json").exists():
            versions.append(entry.name)
    return versions


def list_domains(data_dir: Path) -> list[dict[str, Any]]:
    """Dynamically list domains from registry.json AND domains/*/domain.json."""
    registry = read_registry(data_dir)
    ordered_ids: list[str] = []
    by_id: dict[str, dict[str, Any]] = {}

    for item in registry.get("domains", []):
        if isinstance(item, dict) and item.get("id"):
            did = str(item["id"])
            ordered_ids.append(did)
            by_id[did] = dict(item)

    domains_root = data_dir / "domains"
    if domains_root.exists():
        for entry in sorted(domains_root.iterdir()):
            if not entry.is_dir():
                continue
            djson = entry / "domain.json"
            if not djson.exists():
                continue
            try:
                meta = json.loads(djson.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                continue
            did = str(meta.get("id") or entry.name)
            if did not in by_id:
                ordered_ids.append(did)
                by_id[did] = meta
            else:
                # Prefer domain.json fields as freshest source of truth
                by_id[did].update(meta)

    result: list[dict[str, Any]] = []
    for did in ordered_ids:
        entry = dict(by_id[did])
        versions = list_release_versions(data_dir, did)
        head_version = entry.get("head_version")
        if not head_version and versions:
            head_version = versions[-1]
        entry["id"] = did
        entry["head_version"] = head_version
        entry["versions"] = versions
        entry["has_original_html"] = find_original_html_path(data_dir, did) is not None
        if head_version:
            bpath = release_dir(data_dir, did, head_version) / "bundle.json"
            if bpath.exists():
                bdata = json.loads(bpath.read_text(encoding="utf-8"))
                entry["counts"] = {
                    "entity_types": len(bdata.get("entity_types", [])),
                    "relation_types": len(bdata.get("relation_types", [])),
                    "properties": len(bdata.get("properties", [])),
                    "parameter_catalog": len(bdata.get("parameter_catalog", [])),
                    "sources": len(bdata.get("sources", [])),
                }
        result.append(entry)
    return result


def read_release_bundle(
    data_dir: Path, domain_id: str, version: str | None = None
) -> OntologyBundle:
    """Load OntologyBundle for a release version (defaulting to head_version)."""
    if version is None:
        meta = read_domain_meta(data_dir, domain_id)
        version = str(meta.get("head_version") or "")
        if not version:
            versions = list_release_versions(data_dir, domain_id)
            if not versions:
                raise FileNotFoundError(f"No releases found for domain {domain_id!r}")
            version = versions[-1]
    bpath = release_dir(data_dir, domain_id, version) / "bundle.json"
    if not bpath.exists():
        raise FileNotFoundError(f"Release bundle not found: {domain_id}@{version}")
    return OntologyBundle.model_validate_json(bpath.read_text(encoding="utf-8"))


def read_release_ontology_json(
    data_dir: Path, domain_id: str, version: str
) -> dict[str, Any]:
    """Read standard kg-ontology-1 ontology.json for a release."""
    path = release_dir(data_dir, domain_id, version) / "ontology.json"
    if not path.exists():
        raise FileNotFoundError(f"Release ontology.json not found: {domain_id}@{version}")
    return json.loads(path.read_text(encoding="utf-8"))


def read_release_manifest(
    data_dir: Path, domain_id: str, version: str
) -> dict[str, Any]:
    """Read manifest.json for a release if present."""
    path = release_dir(data_dir, domain_id, version) / "manifest.json"
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def read_release_rules(data_dir: Path, domain_id: str, version: str) -> str:
    """Read domain-rules.txt for a release (or bundle.domain_rules fallback)."""
    path = release_dir(data_dir, domain_id, version) / "domain-rules.txt"
    if path.exists():
        return path.read_text(encoding="utf-8")
    bundle = read_release_bundle(data_dir, domain_id, version)
    return bundle.domain_rules or ""


def read_release_atlas_html(data_dir: Path, domain_id: str, version: str) -> str | None:
    """Read pre-compiled offline atlas.html for a release if it exists."""
    path = release_dir(data_dir, domain_id, version) / "atlas.html"
    if not path.exists():
        return None
    return path.read_text(encoding="utf-8")


def write_release_snapshot(
    data_dir: Path,
    domain_id: str,
    version: str,
    bundle: OntologyBundle,
    ontology_json_dict: dict[str, Any],
    domain_rules: str,
    atlas_html: str,
    manifest: dict[str, Any],
) -> Path:
    """Write all release artifacts into domains/<domain_id>/releases/<version>/."""
    rdir = release_dir(data_dir, domain_id, version)
    rdir.mkdir(parents=True, exist_ok=True)
    _write_json(rdir / "bundle.json", bundle.model_dump(mode="json"))
    _write_json(rdir / "ontology.json", ontology_json_dict)
    _write_text(rdir / "domain-rules.txt", domain_rules)
    _write_text(rdir / "atlas.html", atlas_html)
    _write_json(rdir / "manifest.json", manifest)
    return rdir


def sync_registry_for_domain(
    data_dir: Path,
    domain_id: str,
    display_name: str,
    owner: str,
    head_version: str,
) -> None:
    """Upsert domain metadata in both domain.json and registry.json."""
    now = utc_now_iso()
    dpath = domain_dir(data_dir, domain_id) / "domain.json"
    existing_meta: dict[str, Any] = {}
    if dpath.exists():
        existing_meta = json.loads(dpath.read_text(encoding="utf-8"))
    meta = {
        **existing_meta,
        "id": domain_id,
        "display_name": display_name,
        "owner": owner,
        "head_version": head_version,
        "created_at": existing_meta.get("created_at") or now,
        "updated_at": now,
    }
    write_domain_meta(data_dir, domain_id, meta)

    registry = read_registry(data_dir)
    domains_list: list[dict[str, Any]] = list(registry.get("domains", []))
    found = False
    for idx, item in enumerate(domains_list):
        if item.get("id") == domain_id:
            domains_list[idx] = {
                "id": domain_id,
                "display_name": display_name,
                "owner": owner,
                "head_version": head_version,
            }
            found = True
            break
    if not found:
        domains_list.append(
            {
                "id": domain_id,
                "display_name": display_name,
                "owner": owner,
                "head_version": head_version,
            }
        )
    write_registry(data_dir, {"domains": domains_list, "updated_at": now})


def read_stage_mapping(data_dir: Path, domain_id: str) -> StageMappingSpec:
    """Read stage-mapping.json or return an empty StageMappingSpec."""
    path = domain_dir(data_dir, domain_id) / "stage-mapping.json"
    if not path.exists():
        return StageMappingSpec(domain_id=domain_id)
    return StageMappingSpec.model_validate_json(path.read_text(encoding="utf-8"))


def write_stage_mapping(
    data_dir: Path, domain_id: str, spec: StageMappingSpec
) -> None:
    """Persist stage-mapping.json for a domain."""
    _write_json(
        domain_dir(data_dir, domain_id) / "stage-mapping.json",
        spec.model_dump(mode="json"),
    )


def read_maturity(data_dir: Path, domain_id: str) -> dict[str, MaturityCell]:
    """Read maturity.json into a stage -> MaturityCell map."""
    path = domain_dir(data_dir, domain_id) / "maturity.json"
    cells: dict[str, MaturityCell] = {}
    if path.exists():
        raw = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(raw, dict) and "cells" in raw and isinstance(raw["cells"], dict):
            for stage, cell_data in raw["cells"].items():
                cells[stage] = MaturityCell.model_validate(
                    {"domain_id": domain_id, "stage": stage, **cell_data}
                )
        elif isinstance(raw, list):
            for item in raw:
                cell = MaturityCell.model_validate({"domain_id": domain_id, **item})
                cells[cell.stage] = cell

    for stage in STAGES:
        if stage not in cells:
            cells[stage] = MaturityCell(
                domain_id=domain_id,
                stage=stage,
                level=None,
                source_kind="seed_demo",
                note="待评估（尚未写入成熟度评估）",
            )
    return cells


def write_maturity(
    data_dir: Path, domain_id: str, cells: dict[str, MaturityCell]
) -> None:
    """Write maturity.json for a domain."""
    payload = {
        "domain_id": domain_id,
        "cells": {
            stage: cell.model_dump(mode="json") for stage, cell in cells.items()
        },
    }
    _write_json(domain_dir(data_dir, domain_id) / "maturity.json", payload)


def list_drafts(data_dir: Path, domain_id: str) -> list[TopicDraftBundle]:
    """List all TopicDraftBundles under domains/<domain_id>/drafts/."""
    drafts_root = domain_dir(data_dir, domain_id) / "drafts"
    if not drafts_root.exists():
        return []
    drafts: list[TopicDraftBundle] = []
    for entry in sorted(drafts_root.iterdir()):
        dfile = entry / "draft.json"
        if entry.is_dir() and dfile.exists():
            drafts.append(TopicDraftBundle.model_validate_json(dfile.read_text(encoding="utf-8")))
    drafts.sort(key=lambda d: d.created_at or "", reverse=True)
    return drafts


def read_draft_artifacts(
    data_dir: Path, domain_id: str, draft_id: str
) -> tuple[TopicDraftBundle, OntologyPatch | None, GateReport | None]:
    """Read draft.json, optional patch.json, and optional gate-report.json."""
    ddir = draft_dir(data_dir, domain_id, draft_id)
    dfile = ddir / "draft.json"
    if not dfile.exists():
        raise FileNotFoundError(f"Draft not found: {domain_id}/{draft_id}")
    draft = TopicDraftBundle.model_validate_json(dfile.read_text(encoding="utf-8"))

    pfile = ddir / "patch.json"
    patch = (
        OntologyPatch.model_validate_json(pfile.read_text(encoding="utf-8"))
        if pfile.exists()
        else None
    )

    gfile = ddir / "gate-report.json"
    gate_report = (
        GateReport.model_validate_json(gfile.read_text(encoding="utf-8"))
        if gfile.exists()
        else None
    )
    return draft, patch, gate_report


def write_draft_artifacts(
    data_dir: Path,
    domain_id: str,
    draft: TopicDraftBundle,
    patch: OntologyPatch | None = None,
    gate_report: GateReport | None = None,
) -> Path:
    """Write draft.json, patch.json, and gate-report.json into domains/<domain_id>/drafts/<draft_id>/."""
    ddir = draft_dir(data_dir, domain_id, draft.draft_id)
    ddir.mkdir(parents=True, exist_ok=True)
    _write_json(ddir / "draft.json", draft.model_dump(mode="json"))
    if patch is not None:
        _write_json(ddir / "patch.json", patch.model_dump(mode="json"))
    if gate_report is not None:
        _write_json(ddir / "gate-report.json", gate_report.model_dump(mode="json"))
    return ddir


def find_original_html_path(data_dir: Path, domain_id: str) -> Path | None:
    """Locate the preserved original HTML exhibit in exhibits-original/ if present."""
    ex_dir = domain_dir(data_dir, domain_id) / "exhibits-original"
    if not ex_dir.exists():
        return None
    html_files = sorted(ex_dir.glob("*.html"))
    return html_files[0] if html_files else None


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
                proposal_id, domain_id, baseline_version, target_code, stage, gap_id,
                title, rationale, proposed_change_json, status, proposed_by, created_at, review_comment
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                stored.proposal_id,
                stored.domain_id,
                stored.baseline_version,
                stored.target_code,
                stored.stage,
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
                        domain_id, gap_id, gap_type, stage, target_code, target_name,
                        summary, evidence_detail, confirmation_state, linked_proposal_id,
                        updated_by, updated_at
                    ) VALUES (?, ?, 'candidate_or_missing_quote', ?, ?, '', ?, '', 'linked_proposal', ?, ?, ?)
                    """,
                    (
                        stored.domain_id,
                        stored.gap_id,
                        stored.stage,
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
        next_comment = review_comment if review_comment is not None else row["review_comment"]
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
                domain_id, gap_id, gap_type, stage, target_code, target_name,
                summary, evidence_detail, confirmation_state, linked_proposal_id,
                updated_by, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(domain_id, gap_id) DO UPDATE SET
                gap_type = excluded.gap_type,
                stage = excluded.stage,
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


def _format_evidence_text(
    evidence_list: list[Any], source_doi_by_id: dict[str, str]
) -> str:
    parts: list[str] = []
    for ev in evidence_list:
        doi = ev.doi or source_doi_by_id.get(ev.source_id, "")
        chunks = [x for x in [ev.source_id, doi, ev.location, ev.quote] if x]
        if chunks:
            parts.append(" | ".join(chunks))
    return "\n".join(parts)


def rebuild_fts_index(
    data_dir: Path, domain_id: str, bundle: OntologyBundle
) -> int:
    """Rebuild FTS5 trigram index rows for a domain from its OntologyBundle."""
    sqlite_path = init_sqlite_db(data_dir)
    source_doi_by_id = {s.id: s.doi for s in bundle.sources if s.doi}
    rows: list[tuple[str, ...]] = []

    for kind, items in (
        ("entity", bundle.entity_types),
        ("relation", bundle.relation_types),
        ("attribute", bundle.properties),
        ("parameter", bundle.parameter_catalog),
    ):
        for term in items:
            extra = ""
            if kind == "attribute":
                extra = getattr(term, "datatype", "") or ""
            elif kind == "parameter":
                extra = " ".join(getattr(term, "units", []) or [])
            rows.append(
                (
                    domain_id,
                    bundle.version,
                    kind,
                    term.code,
                    term.name,
                    term.definition,
                    term.module or "",
                    term.why_needed,
                    term.source_note,
                    _format_evidence_text(term.evidence, source_doi_by_id),
                    extra,
                )
            )

    with get_db_connection(sqlite_path) as conn:
        conn.execute("DELETE FROM fts_terms WHERE domain_id = ?", (domain_id,))
        conn.executemany(
            """
            INSERT INTO fts_terms (
                domain_id, version, kind, code, name, definition,
                module, why_needed, source_note, evidence_text, units_or_datatype
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            rows,
        )
    return len(rows)


def sync_all_fts(data_dir: Path) -> dict[str, int]:
    """Rebuild FTS5 index for every dynamically discovered domain's HEAD release."""
    counts: dict[str, int] = {}
    for dom in list_domains(data_dir):
        did = dom["id"]
        head_version = dom.get("head_version")
        if not head_version:
            continue
        bundle = read_release_bundle(data_dir, did, head_version)
        counts[did] = rebuild_fts_index(data_dir, did, bundle)
    return counts
