"""Per-module (M1–M8) partition maturity, version-isolated sign-off, and release sidecar persistence (OW-35 / OW-36)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Literal

from workbench.governance.atlas_coverage import classify_domain_release_modules
from workbench.governance.state_db import get_db_connection, init_sqlite_db
from workbench.governance.store import list_domains, read_release_bundle, release_dir, utc_now_iso
from workbench.meta_schema.atlas_v1 import (
    ATLAS_MODULES,
    ATLAS_MODULE_BY_ID,
    ATLAS_MODULE_IDS,
    require_valid_module_id,
)
from workbench.meta_schema.models import OntologyBundle, OntologyPatch

ModuleReviewStatus = Literal["pending", "approved", "changes_requested"]
MODULE_MATURITY_FILENAME = "module_maturity.json"


def release_target_ref(version: str) -> str:
    clean = str(version or "").strip()
    return f"release:{clean}" if clean else "release:legacy"


def draft_target_ref(draft_id: str) -> str:
    clean = str(draft_id or "").strip()
    return f"draft:{clean}"


def _short_version(ver: str) -> str:
    return str(ver or "").split("+")[0].strip()


def _default_maturity_label(status: str, version: str, *, baseline_count: int = 1) -> str:
    sv = _short_version(version)
    if status == "approved":
        return f"已审定 v{sv}" if sv else "已审定"
    if status == "changes_requested":
        return "需专家修订"
    return "新增分区待审定" if baseline_count == 0 else "待专家审定"


def ensure_module_review_table(data_dir: Path) -> Path:
    """Idempotently ensure version-isolated `domain_module_reviews(domain_id, target_ref, module_id)` exists."""
    sqlite_path = init_sqlite_db(data_dir)
    with get_db_connection(sqlite_path) as conn:
        cols = [
            str(r["name"])
            for r in conn.execute("PRAGMA table_info(domain_module_reviews)").fetchall()
        ]
        if not cols:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS domain_module_reviews (
                    domain_id TEXT NOT NULL,
                    target_ref TEXT NOT NULL,
                    module_id TEXT NOT NULL,
                    version TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'pending',
                    maturity_label TEXT NOT NULL DEFAULT '',
                    reviewer TEXT NOT NULL DEFAULT '',
                    comment TEXT NOT NULL DEFAULT '',
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (domain_id, target_ref, module_id)
                )
                """
            )
        elif "target_ref" not in cols:
            conn.execute(
                """
                CREATE TABLE domain_module_reviews_v2 (
                    domain_id TEXT NOT NULL,
                    target_ref TEXT NOT NULL,
                    module_id TEXT NOT NULL,
                    version TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'pending',
                    maturity_label TEXT NOT NULL DEFAULT '',
                    reviewer TEXT NOT NULL DEFAULT '',
                    comment TEXT NOT NULL DEFAULT '',
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (domain_id, target_ref, module_id)
                )
                """
            )
            conn.execute(
                """
                INSERT INTO domain_module_reviews_v2 (
                    domain_id, target_ref, module_id, version, status,
                    maturity_label, reviewer, comment, updated_at
                )
                SELECT
                    domain_id,
                    CASE WHEN trim(coalesce(version, '')) != ''
                         THEN 'release:' || trim(version)
                         ELSE 'release:legacy' END,
                    module_id,
                    coalesce(version, ''),
                    coalesce(status, 'approved'),
                    coalesce(maturity_label, ''),
                    coalesce(reviewer, ''),
                    coalesce(comment, ''),
                    coalesce(updated_at, '')
                FROM domain_module_reviews
                """
            )
            conn.execute("DROP TABLE domain_module_reviews")
            conn.execute("ALTER TABLE domain_module_reviews_v2 RENAME TO domain_module_reviews")
    return sqlite_path


def release_module_maturity_path(data_dir: Path, domain_id: str, version: str) -> Path:
    return release_dir(data_dir, domain_id, version) / MODULE_MATURITY_FILENAME


def read_release_module_maturity_sidecar(
    data_dir: Path,
    domain_id: str,
    version: str,
) -> dict[str, dict[str, Any]]:
    """Read immutable per-version `releases/<version>/module_maturity.json` sidecar if present."""
    clean_ver = str(version or "").strip()
    if not clean_ver:
        return {}
    path = release_module_maturity_path(data_dir, domain_id, clean_ver)
    if not path.is_file():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}
    items = raw.get("modules") if isinstance(raw, dict) else None
    if not isinstance(items, list):
        return {}
    out: dict[str, dict[str, Any]] = {}
    for item in items:
        if not isinstance(item, dict):
            continue
        mid = str(item.get("module_id") or "").strip().upper()
        if mid not in ATLAS_MODULE_BY_ID:
            continue
        r_status = str(item.get("review_status") or item.get("status") or "").strip()
        if r_status not in ("approved", "pending", "changes_requested"):
            continue
        out[mid] = {
            "domain_id": domain_id,
            "target_ref": release_target_ref(clean_ver),
            "module_id": mid,
            "version": str(item.get("version") or clean_ver),
            "status": r_status,
            "maturity_label": str(item.get("maturity_label") or ""),
            "reviewer": str(item.get("reviewer") or ""),
            "comment": str(item.get("comment") or ""),
            "updated_at": str(item.get("updated_at") or ""),
        }
    return out


def write_release_module_maturity_sidecar(
    data_dir: Path,
    domain_id: str,
    version: str,
    modules: list[dict[str, Any]],
    *,
    cross_module_edge_count: int = 0,
) -> Path:
    """Persist per-version 8-partition maturity sidecar inside `releases/<new_version>/module_maturity.json`."""
    path = release_module_maturity_path(data_dir, domain_id, version)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema_version": "1.0",
        "domain_id": domain_id,
        "version": version,
        "cross_module_edge_count": int(cross_module_edge_count),
        "updated_at": utc_now_iso(),
        "modules": modules,
    }
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)
    return path


def list_domain_module_reviews(
    data_dir: Path,
    domain_id: str,
    *,
    target_ref: str | None = None,
    version: str | None = None,
) -> dict[str, dict[str, Any]]:
    """Return persisted per-module sign-off rows strictly scoped to `target_ref` or `release:<version>`."""
    eff_ref = (target_ref or "").strip() or (
        release_target_ref(version) if str(version or "").strip() else ""
    )
    if not eff_ref:
        return {}
    sqlite_path = ensure_module_review_table(data_dir)
    with get_db_connection(sqlite_path) as conn:
        rows = conn.execute(
            "SELECT * FROM domain_module_reviews WHERE domain_id = ? AND target_ref = ?",
            (domain_id, eff_ref),
        ).fetchall()
    out: dict[str, dict[str, Any]] = {}
    for r in rows:
        mid = str(r["module_id"])
        out[mid] = {
            "domain_id": str(r["domain_id"]),
            "target_ref": str(r["target_ref"]),
            "module_id": mid,
            "version": str(r["version"] or ""),
            "status": str(r["status"] or "pending"),
            "maturity_label": str(r["maturity_label"] or ""),
            "reviewer": str(r["reviewer"] or ""),
            "comment": str(r["comment"] or ""),
            "updated_at": str(r["updated_at"] or ""),
        }
    return out


def upsert_domain_module_review(
    data_dir: Path,
    domain_id: str,
    module_id: str,
    *,
    target_ref: str | None = None,
    version: str = "",
    status: ModuleReviewStatus = "approved",
    reviewer: str = "",
    comment: str = "",
    maturity_label: str = "",
) -> dict[str, Any]:
    """Persist expert review / maturity status for one `(domain_id, target_ref, module_id)` coordinate."""
    mid = require_valid_module_id(module_id)
    eff_ref = (target_ref or "").strip() or release_target_ref(version)
    sqlite_path = ensure_module_review_table(data_dir)
    now = utc_now_iso()
    eff_label = (maturity_label or "").strip() or _default_maturity_label(status, version)

    with get_db_connection(sqlite_path) as conn:
        conn.execute(
            """
            INSERT INTO domain_module_reviews (
                domain_id, target_ref, module_id, version, status,
                maturity_label, reviewer, comment, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(domain_id, target_ref, module_id) DO UPDATE SET
                version = excluded.version,
                status = excluded.status,
                maturity_label = excluded.maturity_label,
                reviewer = excluded.reviewer,
                comment = excluded.comment,
                updated_at = excluded.updated_at
            """,
            (domain_id, eff_ref, mid, version, status, eff_label, reviewer, comment, now),
        )
    return {
        "domain_id": domain_id,
        "target_ref": eff_ref,
        "module_id": mid,
        "version": version,
        "status": status,
        "maturity_label": eff_label,
        "reviewer": reviewer,
        "comment": comment,
        "updated_at": now,
    }


def count_cross_module_edges(
    bundle: OntologyBundle,
    primary_map: dict[str, str],
) -> tuple[int, dict[str, int]]:
    """Count active relations linking nodes across distinct M1–M8 partitions."""
    total_cross = 0
    per_module: dict[str, int] = {mid: 0 for mid in ATLAS_MODULE_IDS}
    for rel in bundle.relation_types:
        if rel.lifecycle_status == "deprecated":
            continue
        src_mods = {primary_map[s] for s in rel.source if s in primary_map}
        tgt_mods = {primary_map[t] for t in rel.target if t in primary_map}
        if not src_mods or not tgt_mods:
            continue
        if any(sm != tm for sm in src_mods for tm in tgt_mods):
            total_cross += 1
            for mid in src_mods | tgt_mods:
                if mid in per_module:
                    per_module[mid] += 1
    return total_cross, per_module


def compute_domain_module_maturity(
    data_dir: Path,
    domain_id: str,
    bundle: OntologyBundle,
) -> tuple[list[dict[str, Any]], int]:
    """Compute version-isolated per-module M1–M8 maturity & cross-partition connectivity for one release."""
    _assignments, primary, counts = classify_domain_release_modules(data_dir, domain_id, bundle)
    total_cross, cross_by_mod = count_cross_module_edges(bundle, primary)
    sidecar_reviews = read_release_module_maturity_sidecar(data_dir, domain_id, bundle.version)
    sqlite_reviews = list_domain_module_reviews(data_dir, domain_id, version=bundle.version)
    saved_reviews = {**sidecar_reviews, **sqlite_reviews}
    short_ver = _short_version(bundle.version)

    rows: list[dict[str, Any]] = []
    for mod in ATLAS_MODULES:
        mid = mod["id"]
        term_count = int(counts.get(mid, 0))
        ent_cnt = sum(
            1 for e in bundle.entity_types if e.lifecycle_status != "deprecated" and primary.get(e.code) == mid
        )
        rel_cnt = sum(
            1 for r in bundle.relation_types if r.lifecycle_status != "deprecated" and primary.get(r.code) == mid
        )
        param_cnt = sum(
            1 for p in bundle.parameter_catalog if p.lifecycle_status != "deprecated" and primary.get(p.code) == mid
        )
        saved = saved_reviews.get(mid)
        if term_count == 0:
            r_status = "unbuilt"
            m_label = "未建分区 · 可增量扩充"
            mod_ver = bundle.version
        elif saved:
            r_status = str(saved["status"])
            mod_ver = str(saved.get("version") or bundle.version)
            m_label = str(saved.get("maturity_label") or "") or _default_maturity_label(r_status, mod_ver)
        else:
            r_status = "approved"
            mod_ver = bundle.version
            m_label = f"已发布 v{short_ver}" if short_ver else "已发布"

        rows.append(
            {
                "module_id": mid,
                "module_name": mod["name"],
                "domain": mod["domain"],
                "status": "mounted" if term_count > 0 else "unbuilt",
                "term_count": term_count,
                "entity_count": ent_cnt,
                "relation_count": rel_cnt,
                "parameter_count": param_cnt,
                "cross_module_edge_count": int(cross_by_mod.get(mid, 0)),
                "review_status": r_status,
                "maturity_label": m_label,
                "version": mod_ver,
                "reviewer": saved["reviewer"] if saved else "",
                "comment": saved["comment"] if saved else "",
                "updated_at": saved["updated_at"] if saved else "",
            }
        )
    return rows, total_cross


def compute_draft_module_summary(
    data_dir: Path,
    domain_id: str,
    baseline: OntologyBundle,
    merged: OntologyBundle,
    patch: OntologyPatch,
    draft_module_reviews: dict[str, dict[str, Any]] | None = None,
    *,
    draft_id: str | None = None,
) -> tuple[list[dict[str, Any]], dict[str, str]]:
    """Compute M1–M8 change summary, maturity & expert sign-off states for a draft diff."""
    _, base_primary, base_counts = classify_domain_release_modules(data_dir, domain_id, baseline)
    _, merged_primary, merged_counts = classify_domain_release_modules(data_dir, domain_id, merged)
    base_sidecar = read_release_module_maturity_sidecar(data_dir, domain_id, baseline.version)
    base_sqlite = list_domain_module_reviews(data_dir, domain_id, version=baseline.version)
    saved_domain_reviews = {**base_sidecar, **base_sqlite}

    sqlite_draft_reviews = (
        list_domain_module_reviews(data_dir, domain_id, target_ref=draft_target_ref(draft_id))
        if draft_id
        else {}
    )
    draft_reviews: dict[str, dict[str, Any]] = {**sqlite_draft_reviews, **(draft_module_reviews or {})}

    code_to_module: dict[str, str] = {**base_primary, **merged_primary}
    added_by_mod: dict[str, list[str]] = {mid: [] for mid in ATLAS_MODULE_IDS}
    modified_by_mod: dict[str, list[str]] = {mid: [] for mid in ATLAS_MODULE_IDS}
    removed_by_mod: dict[str, list[str]] = {mid: [] for mid in ATLAS_MODULE_IDS}

    for entry in patch.entries:
        mid = merged_primary.get(entry.code) or base_primary.get(entry.code) or "M2"
        if mid not in ATLAS_MODULE_BY_ID:
            mid = "M2"
        code_to_module[entry.code] = mid
        if entry.op == "add":
            added_by_mod[mid].append(entry.code)
        elif entry.op == "modify":
            modified_by_mod[mid].append(entry.code)
        else:
            removed_by_mod[mid].append(entry.code)

    summary_rows: list[dict[str, Any]] = []
    for mod in ATLAS_MODULES:
        mid = mod["id"]
        b_cnt = int(base_counts.get(mid, 0))
        m_cnt = int(merged_counts.get(mid, 0))
        add_cnt = len(added_by_mod[mid])
        mod_cnt = len(modified_by_mod[mid])
        rem_cnt = len(removed_by_mod[mid])
        touched_codes = added_by_mod[mid] + modified_by_mod[mid] + removed_by_mod[mid]
        touched_cnt = len(touched_codes)

        drev = draft_reviews.get(mid) if isinstance(draft_reviews.get(mid), dict) else None
        if drev and drev.get("status") in ("approved", "changes_requested", "pending"):
            rev_status = str(drev["status"])
            reviewer = str(drev.get("reviewer") or "")
            comment = str(drev.get("comment") or "")
            reviewed_at = str(drev.get("updated_at") or "")
        elif touched_cnt > 0:
            rev_status = "pending"
            reviewer = ""
            comment = ""
            reviewed_at = ""
        elif m_cnt > 0:
            rev_status = "untouched"
            srev = saved_domain_reviews.get(mid)
            reviewer = str(srev.get("reviewer") or "") if srev else ""
            comment = str(srev.get("comment") or "") if srev else ""
            reviewed_at = str(srev.get("updated_at") or "") if srev else ""
        else:
            rev_status = "unbuilt"
            reviewer = ""
            comment = ""
            reviewed_at = ""

        if rev_status == "approved":
            maturity_label = "专家已审定"
        elif rev_status == "changes_requested":
            maturity_label = "需按意见修订"
        elif rev_status == "pending":
            maturity_label = "新增分区待审定" if b_cnt == 0 else "增量变更待审定"
        elif rev_status == "untouched":
            maturity_label = "既有稳定分区"
        else:
            maturity_label = "未建分区"

        summary_rows.append(
            {
                "module_id": mid,
                "module_name": mod["name"],
                "domain": mod["domain"],
                "baseline_count": b_cnt,
                "merged_count": m_cnt,
                "added_count": add_cnt,
                "modified_count": mod_cnt,
                "removed_count": rem_cnt,
                "touched_count": touched_cnt,
                "touched_codes": touched_codes,
                "review_status": rev_status,
                "maturity_label": maturity_label,
                "reviewer": reviewer,
                "comment": comment,
                "reviewed_at": reviewed_at,
            }
        )
    return summary_rows, code_to_module


def record_release_module_maturity(
    data_dir: Path,
    domain_id: str,
    *,
    head_bundle: OntologyBundle,
    released_bundle: OntologyBundle,
    patch: OntologyPatch,
    draft_id: str,
    draft_module_reviews: dict[str, dict[str, Any]] | None,
    target_version: str,
    actor_name: str,
) -> list[dict[str, Any]]:
    """Persist differentiated per-module maturity for a new release and write `module_maturity.json` sidecar.

    - Explicitly signed-off partitions (`approved`) stay `approved` at `target_version`;
    - Touched partitions without explicit `approved` (or explicitly `pending`/`changes_requested`)
      preserve their true `pending` / `changes_requested` state instead of being overwritten to `approved`;
    - Untouched existing partitions inherit their prior release's maturity/version;
    - Unbuilt partitions (`merged_count == 0`) remain unbuilt.
    """
    prev_rows, _ = compute_domain_module_maturity(data_dir, domain_id, head_bundle)
    prev_by_mod = {str(r["module_id"]): r for r in prev_rows}

    sqlite_draft = list_domain_module_reviews(data_dir, domain_id, target_ref=draft_target_ref(draft_id))
    merged_draft_reviews: dict[str, dict[str, Any]] = {**sqlite_draft, **(draft_module_reviews or {})}
    mod_rows, _ = compute_draft_module_summary(
        data_dir,
        domain_id,
        head_bundle,
        released_bundle,
        patch,
        merged_draft_reviews,
        draft_id=draft_id,
    )
    rel_ref = release_target_ref(target_version)

    for mrow in mod_rows:
        mid = str(mrow["module_id"])
        if int(mrow["merged_count"]) == 0:
            continue
        drev = merged_draft_reviews.get(mid) if isinstance(merged_draft_reviews.get(mid), dict) else None
        if int(mrow["touched_count"]) > 0 or drev is not None:
            raw_st = str(drev.get("status") or "").strip() if drev else ""
            eff_st: ModuleReviewStatus = (
                raw_st if raw_st in ("approved", "pending", "changes_requested") else "pending"  # type: ignore[assignment]
            )
            eff_reviewer = str(drev.get("reviewer") or "").strip() if drev else ""
            if eff_st == "approved" and not eff_reviewer:
                eff_reviewer = actor_name
            eff_comment = str(drev.get("comment") or "").strip() if drev else ""
            eff_label = _default_maturity_label(
                eff_st, target_version, baseline_count=int(mrow["baseline_count"])
            )
            upsert_domain_module_review(
                data_dir,
                domain_id,
                mid,
                target_ref=rel_ref,
                version=target_version,
                status=eff_st,
                reviewer=eff_reviewer,
                comment=eff_comment,
                maturity_label=eff_label,
            )
        else:
            prev = prev_by_mod.get(mid)
            prev_st_raw = str(prev.get("review_status") or "approved") if prev else "approved"
            prev_st: ModuleReviewStatus = (
                prev_st_raw if prev_st_raw in ("approved", "pending", "changes_requested") else "approved"  # type: ignore[assignment]
            )
            prev_ver = str(prev.get("version") or head_bundle.version) if prev else head_bundle.version
            prev_label = (
                str(prev.get("maturity_label") or "")
                if prev
                else _default_maturity_label(prev_st, prev_ver)
            )
            upsert_domain_module_review(
                data_dir,
                domain_id,
                mid,
                target_ref=rel_ref,
                version=prev_ver,
                status=prev_st,
                reviewer=str(prev.get("reviewer") or "") if prev else "",
                comment=str(prev.get("comment") or "") if prev else "",
                maturity_label=prev_label,
            )

    final_rows, final_cross = compute_domain_module_maturity(data_dir, domain_id, released_bundle)
    write_release_module_maturity_sidecar(
        data_dir,
        domain_id,
        target_version,
        final_rows,
        cross_module_edge_count=final_cross,
    )
    return final_rows


def build_domains_world_model_overview(data_dir: Path) -> list[dict[str, Any]]:
    """Build material-level World Model overview cards (one unified graph, 8 partitions per material)."""
    overview: list[dict[str, Any]] = []
    for dom in list_domains(data_dir):
        did = str(dom.get("id") or "").strip()
        if not did:
            continue
        dname = str(dom.get("display_name") or did).strip()
        ver = str(dom.get("head_version") or "").strip()
        if not ver:
            continue
        try:
            bundle = read_release_bundle(data_dir, did, ver)
        except (FileNotFoundError, ValueError):
            continue
        module_rows, cross_edges = compute_domain_module_maturity(data_dir, did, bundle)
        total_terms = sum(int(m["term_count"]) for m in module_rows)
        mounted_mods = sum(1 for m in module_rows if int(m["term_count"]) > 0)
        overview.append(
            {
                "domain_id": did,
                "domain_name": dname,
                "version": ver,
                "total_terms": total_terms,
                "mounted_module_count": mounted_mods,
                "total_modules": len(ATLAS_MODULE_IDS),
                "cross_module_edge_count": cross_edges,
                "modules": module_rows,
            }
        )
    return overview


__all__ = [
    "MODULE_MATURITY_FILENAME",
    "ModuleReviewStatus",
    "build_domains_world_model_overview",
    "compute_domain_module_maturity",
    "compute_draft_module_summary",
    "count_cross_module_edges",
    "draft_target_ref",
    "ensure_module_review_table",
    "list_domain_module_reviews",
    "read_release_module_maturity_sidecar",
    "record_release_module_maturity",
    "release_module_maturity_path",
    "release_target_ref",
    "upsert_domain_module_review",
    "write_release_module_maturity_sidecar",
]
