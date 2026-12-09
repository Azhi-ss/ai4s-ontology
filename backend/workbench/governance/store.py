"""Unified facade re-exporting snapshot_store, state_db, and qa_engine FTS sync helpers."""

from __future__ import annotations

from pathlib import Path

from workbench.governance.snapshot_store import (
    STAGES,
    domain_dir,
    draft_dir,
    list_domains,
    list_drafts,
    list_release_versions,
    load_domain_corpus,
    load_domain_parsed_docs,
    read_domain_meta,
    read_draft_artifacts,
    read_evidence_annotations,
    read_literature_manifest,
    read_maturity,
    read_registry,
    read_release_atlas_html,
    read_release_bundle,
    read_release_manifest,
    read_release_ontology_json,
    read_release_rules,
    read_stage_mapping,
    release_dir,
    sync_registry_for_domain,
    utc_now_iso,
    write_domain_meta,
    write_draft_artifacts,
    write_evidence_annotations,
    write_literature_manifest,
    write_maturity,
    write_registry,
    write_release_snapshot,
    write_stage_mapping,
)
from workbench.governance.state_db import (
    append_review_event,
    create_proposal,
    get_db_connection,
    get_sqlite_path,
    init_sqlite_db,
    list_gap_states,
    list_proposals,
    list_review_events,
    update_proposal,
    upsert_gap_state,
)
from workbench.meta_schema.models import OntologyBundle
from workbench.qa_engine.fts_index import rebuild_bundle_fts


def rebuild_fts_index(
    data_dir: Path, domain_id: str, bundle: OntologyBundle
) -> int:
    """Delegate FTS5 trigram rebuild to qa_engine.fts_index."""
    sqlite_path = init_sqlite_db(data_dir)
    return rebuild_bundle_fts(sqlite_path, domain_id, bundle)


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


__all__ = [
    "STAGES",
    "append_review_event",
    "create_proposal",
    "domain_dir",
    "draft_dir",
    "get_db_connection",
    "get_sqlite_path",
    "init_sqlite_db",
    "list_domains",
    "list_drafts",
    "list_gap_states",
    "list_proposals",
    "list_release_versions",
    "list_review_events",
    "load_domain_corpus",
    "load_domain_parsed_docs",
    "read_domain_meta",
    "read_draft_artifacts",
    "read_evidence_annotations",
    "read_literature_manifest",
    "read_maturity",
    "read_registry",
    "read_release_atlas_html",
    "read_release_bundle",
    "read_release_manifest",
    "read_release_ontology_json",
    "read_release_rules",
    "read_stage_mapping",
    "rebuild_fts_index",
    "release_dir",
    "sync_all_fts",
    "sync_registry_for_domain",
    "update_proposal",
    "upsert_gap_state",
    "utc_now_iso",
    "write_domain_meta",
    "write_draft_artifacts",
    "write_evidence_annotations",
    "write_literature_manifest",
    "write_maturity",
    "write_registry",
    "write_release_snapshot",
    "write_stage_mapping",
]
