"""Draft review, rebase, structural gate enforcement, and single-owner release transactions."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from workbench.actor import ActorContext
from workbench.governance.git_repo import (
    commit_paths_if_dirty,
    create_release_tag,
    ensure_data_git_repo,
)
from workbench.governance.store import (
    append_review_event,
    list_release_versions,
    load_domain_corpus,
    read_domain_meta,
    read_draft_artifacts,
    read_release_bundle,
    rebuild_fts_index,
    release_dir,
    sync_registry_for_domain,
    utc_now_iso,
    write_draft_artifacts,
    write_release_snapshot,
)
from workbench.meta_schema.converter import compute_canonical_sha256, export_kg_ontology_1
from workbench.meta_schema.diff_engine import (
    compute_patch,
    rebase_draft,
    sync_gate_mutations_to_draft,
)
from workbench.meta_schema.html_compiler import compile_offline_atlas_html
from workbench.meta_schema.models import (
    GateReport,
    OntologyBundle,
    OntologyPatch,
    RebaseResult,
    TopicDraftBundle,
)
from workbench.meta_schema.structural_gate import evaluate_structural_gate, iter_bundle_terms


class DraftConflictError(Exception):
    """Raised when a draft operation conflicts with current HEAD or draft state (HTTP 409)."""


class GateBlockedError(Exception):
    """Raised when StructuralGate blocks draft release (HTTP 422)."""

    def __init__(self, gate_report: GateReport, message: str = "StructuralGate validation failed"):
        super().__init__(message)
        self.gate_report = gate_report


def recommend_next_version(current_version: str, bump: str = "patch") -> str:
    """Suggest the next immutable version string preserving +import.N or SemVer conventions."""
    import_match = re.match(r"^(.*?\+import\.)(\d+)$", current_version.strip())
    if import_match:
        prefix, num = import_match.groups()
        return f"{prefix}{int(num) + 1}"

    semver_match = re.match(r"^(\d+)\.(\d+)\.(\d+)(.*)$", current_version.strip())
    if semver_match:
        major, minor, patch, _suffix = semver_match.groups()
        if bump == "major":
            return f"{int(major) + 1}.0.0"
        if bump == "minor":
            return f"{major}.{int(minor) + 1}.0"
        return f"{major}.{minor}.{int(patch) + 1}"

    two_part = re.match(r"^(\d+)\.(\d+)$", current_version.strip())
    if two_part:
        major, minor = two_part.groups()
        if bump == "major":
            return f"{int(major) + 1}.0"
        return f"{major}.{int(minor) + 1}"

    return f"{current_version.strip()}.1"


def collect_historical_codes(
    data_dir: Path, domain_id: str
) -> dict[str, tuple[str, str]]:
    """Collect (kind, iri) for every code published across all releases of a domain."""
    history: dict[str, tuple[str, str]] = {}
    for ver in list_release_versions(data_dir, domain_id):
        bundle = read_release_bundle(data_dir, domain_id, ver)
        for kind, term in iter_bundle_terms(bundle):
            history.setdefault(term.code, (kind, term.iri))
    return history


def submit_or_update_draft(
    data_dir: Path,
    domain_id: str,
    draft: TopicDraftBundle,
    actor: ActorContext,
    *,
    raw_kg_payload: dict[str, Any] | None = None,
) -> tuple[TopicDraftBundle, OntologyPatch, GateReport, OntologyBundle]:
    """Compute patch and StructuralGate report for a draft and persist artifacts."""
    baseline = read_release_bundle(data_dir, domain_id, draft.baseline_version)
    now = utc_now_iso()
    normalized_draft = draft.model_copy(
        update={
            "domain_id": domain_id,
            "baseline_sha256": draft.baseline_sha256 or baseline.sha256,
            "proposed_by": draft.proposed_by or actor.name,
            "created_at": draft.created_at or now,
        }
    )

    patch, merged = compute_patch(baseline, normalized_draft)
    historical_codes = collect_historical_codes(data_dir, domain_id)
    manifest, parsed_docs = load_domain_corpus(data_dir, domain_id)
    gate_report = evaluate_structural_gate(
        baseline,
        patch,
        merged,
        historical_codes=historical_codes,
        allow_auto_downgrade=True,
        raw_kg_payload=raw_kg_payload,
        package_codes=normalized_draft.declared_upserted_codes(),
        modeling_notes=normalized_draft.modeling_notes,
        literature_manifest=manifest,
        parsed_docs=parsed_docs,
    )
    if any(err.rule_id == "G01" for err in gate_report.errors):
        raise GateBlockedError(
            gate_report,
            "G01 包头与容量上限校验未通过，已阻断草稿导入。",
        )
    touched_codes = {e.code for e in patch.entries if e.op in ("add", "modify")}
    synced_draft = sync_gate_mutations_to_draft(normalized_draft, merged, touched_codes)
    if synced_draft is not normalized_draft:
        normalized_draft = synced_draft
        patch, merged = compute_patch(baseline, normalized_draft)

    write_draft_artifacts(
        data_dir,
        domain_id,
        normalized_draft,
        patch=patch,
        gate_report=gate_report,
    )
    append_review_event(
        data_dir,
        domain_id=domain_id,
        entity_type="draft",
        entity_id=normalized_draft.draft_id,
        action="submitted",
        actor=actor,
        comment=normalized_draft.title,
        payload={
            "baseline_version": normalized_draft.baseline_version,
            "import_mode": normalized_draft.import_mode,
            "gate_passed": gate_report.passed,
            "patch_entries": len(patch.entries),
            "downgraded_codes": gate_report.downgraded_codes,
        },
    )
    return normalized_draft, patch, gate_report, merged


def reject_draft(
    data_dir: Path,
    domain_id: str,
    draft_id: str,
    comment: str,
    actor: ActorContext,
) -> TopicDraftBundle:
    """Reject a pending draft with owner comment and persist audit trail."""
    draft, patch, gate_report = read_draft_artifacts(data_dir, domain_id, draft_id)
    if draft.status == "approved_released":
        raise DraftConflictError(
            f"Draft {draft_id!r} is already released as {draft.released_version!r}."
        )
    now = utc_now_iso()
    updated = draft.model_copy(
        update={
            "status": "rejected",
            "review_comment": comment,
            "reviewed_by": actor.name,
            "reviewed_at": now,
        }
    )
    write_draft_artifacts(data_dir, domain_id, updated, patch=patch, gate_report=gate_report)
    append_review_event(
        data_dir,
        domain_id=domain_id,
        entity_type="draft",
        entity_id=draft_id,
        action="rejected",
        actor=actor,
        comment=comment,
    )
    return updated


def rebase_draft_to_head(
    data_dir: Path,
    domain_id: str,
    draft_id: str,
    actor: ActorContext,
) -> RebaseResult:
    """Rebase a draft from its original baseline onto current domain HEAD."""
    draft, patch, gate_report = read_draft_artifacts(data_dir, domain_id, draft_id)
    if draft.status in ("approved_released", "rejected"):
        raise DraftConflictError(
            f"Draft {draft_id!r} with status {draft.status!r} cannot be rebased."
        )
    meta = read_domain_meta(data_dir, domain_id)
    head_version = str(meta["head_version"])
    old_baseline = read_release_bundle(data_dir, domain_id, draft.baseline_version)
    new_head = read_release_bundle(data_dir, domain_id, head_version)
    historical_codes = collect_historical_codes(data_dir, domain_id)
    manifest, parsed_docs = load_domain_corpus(data_dir, domain_id)

    result = rebase_draft(
        old_baseline,
        new_head,
        draft,
        historical_codes=historical_codes,
        literature_manifest=manifest,
        parsed_docs=parsed_docs,
    )
    if result.success and result.updated_draft is not None:
        rebased_draft = result.updated_draft.model_copy(
            update={"status": "draft_for_audit"}
        )
        write_draft_artifacts(
            data_dir,
            domain_id,
            rebased_draft,
            patch=result.patch,
            gate_report=result.gate_report,
        )
        append_review_event(
            data_dir,
            domain_id=domain_id,
            entity_type="draft",
            entity_id=draft_id,
            action="rebased",
            actor=actor,
            comment=f"Rebased from {draft.baseline_version} to {head_version}",
        )
        return result.model_copy(update={"updated_draft": rebased_draft})

    blocked_draft = draft.model_copy(update={"status": "needs_rebase"})
    write_draft_artifacts(
        data_dir, domain_id, blocked_draft, patch=patch, gate_report=gate_report
    )
    append_review_event(
        data_dir,
        domain_id=domain_id,
        entity_type="draft",
        entity_id=draft_id,
        action="rebase_conflict",
        actor=actor,
        comment=f"{len(result.conflicts)} conflicts detected against {head_version}",
    )
    return result


def approve_and_release_draft(
    data_dir: Path,
    domain_id: str,
    draft_id: str,
    actor: ActorContext,
    new_version: str | None = None,
    review_comment: str = "",
    echarts_bundle_path: Path | None = None,
) -> dict[str, Any]:
    """Validate StructuralGate, write immutable release snapshot, update FTS5, commit and tag Git."""
    meta = read_domain_meta(data_dir, domain_id)
    head_version = str(meta["head_version"])
    head_bundle = read_release_bundle(data_dir, domain_id, head_version)

    draft, _old_patch, _old_gate = read_draft_artifacts(data_dir, domain_id, draft_id)
    if draft.status != "draft_for_audit":
        raise DraftConflictError(
            f"Draft {draft_id!r} must have status 'draft_for_audit', got {draft.status!r}."
        )
    if draft.baseline_version != head_version:
        raise DraftConflictError(
            f"Draft baseline {draft.baseline_version!r} differs from domain HEAD {head_version!r}; rebase required."
        )

    patch, merged = compute_patch(head_bundle, draft)
    historical_codes = collect_historical_codes(data_dir, domain_id)
    manifest, parsed_docs = load_domain_corpus(data_dir, domain_id)
    gate_report = evaluate_structural_gate(
        head_bundle,
        patch,
        merged,
        historical_codes=historical_codes,
        allow_auto_downgrade=False,
        package_codes=draft.declared_upserted_codes(),
        modeling_notes=draft.modeling_notes,
        literature_manifest=manifest,
        parsed_docs=parsed_docs,
    )
    if not gate_report.passed:
        write_draft_artifacts(
            data_dir, domain_id, draft, patch=patch, gate_report=gate_report
        )
        raise GateBlockedError(gate_report)

    target_version = (new_version or "").strip() or recommend_next_version(head_version)
    if "/" in target_version or ".." in target_version:
        raise DraftConflictError(f"Invalid target version: {target_version!r}")
    if release_dir(data_dir, domain_id, target_version).exists():
        raise DraftConflictError(
            f"Release version {target_version!r} already exists for domain {domain_id!r}."
        )

    now = utc_now_iso()
    domain_rules = merged.domain_rules or ""
    bundle_for_hash = merged.model_copy(update={"version": target_version, "sha256": ""})
    new_sha256 = compute_canonical_sha256(bundle_for_hash.model_dump(mode="json"))
    released_bundle = bundle_for_hash.model_copy(update={"sha256": new_sha256})

    kg_proj = export_kg_ontology_1(released_bundle)
    atlas_html = compile_offline_atlas_html(
        released_bundle, echarts_js_path=echarts_bundle_path
    )
    manifest = {
        "domain_id": domain_id,
        "version": target_version,
        "parent_version": head_version,
        "package_sha256": released_bundle.sha256,
        "file_sha256": compute_canonical_sha256(kg_proj),
        "draft_id": draft_id,
        "released_by": actor.name,
        "released_by_email": actor.email,
        "released_at": now,
        "patch_entry_count": len(patch.entries),
    }

    write_release_snapshot(
        data_dir=data_dir,
        domain_id=domain_id,
        version=target_version,
        bundle=released_bundle,
        ontology_json_dict=kg_proj,
        domain_rules=domain_rules,
        atlas_html=atlas_html,
        manifest=manifest,
    )
    sync_registry_for_domain(
        data_dir=data_dir,
        domain_id=domain_id,
        display_name=str(meta.get("display_name") or released_bundle.domain_name),
        owner=str(meta.get("owner") or actor.name),
        head_version=target_version,
    )

    released_draft = draft.model_copy(
        update={
            "status": "approved_released",
            "review_comment": review_comment,
            "reviewed_by": actor.name,
            "reviewed_at": now,
            "released_version": target_version,
        }
    )
    write_draft_artifacts(
        data_dir, domain_id, released_draft, patch=patch, gate_report=gate_report
    )

    rebuild_fts_index(data_dir, domain_id, released_bundle)
    append_review_event(
        data_dir,
        domain_id=domain_id,
        entity_type="release",
        entity_id=target_version,
        action="approved_released",
        actor=actor,
        comment=review_comment or f"Released {target_version} from draft {draft_id}",
        payload={"draft_id": draft_id, "parent_version": head_version},
    )

    ensure_data_git_repo(data_dir, actor)
    commit_msg = (
        f"release({domain_id}): {target_version} from draft {draft_id}\n\n"
        f"Parent: {head_version}\n"
        f"Owner: {actor.name} <{actor.email}>"
    )
    release_paths = [
        ".gitignore",
        "registry.json",
        f"domains/{domain_id}/domain.json",
        f"domains/{domain_id}/releases/{target_version}",
        f"domains/{domain_id}/drafts/{draft_id}",
    ]
    commit_sha = commit_paths_if_dirty(data_dir, release_paths, commit_msg, actor)
    tag_name = create_release_tag(
        data_dir,
        domain_id,
        target_version,
        actor,
        message=f"Release {domain_id} {target_version}: {released_draft.title}",
        exist_ok=False,
    )

    return {
        "domain_id": domain_id,
        "version": target_version,
        "parent_version": head_version,
        "draft_id": draft_id,
        "commit_sha": commit_sha,
        "tag": tag_name,
        "manifest": manifest,
        "gate_report": gate_report.model_dump(mode="json"),
    }
