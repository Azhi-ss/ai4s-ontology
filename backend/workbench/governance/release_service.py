"""Draft review, rebase, structural gate enforcement, and single-owner release transactions."""

from __future__ import annotations

import copy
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
    GateIssue,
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

    def __init__(
        self,
        gate_report: GateReport,
        message: str = "StructuralGate validation failed",
        *,
        excluded_codes: list[str] | None = None,
        affected_codes: list[str] | None = None,
        dependencies: list[dict[str, Any]] | None = None,
    ):
        super().__init__(message)
        self.gate_report = gate_report
        self.excluded_codes = list(excluded_codes or [])
        self.affected_codes = list(affected_codes or [])
        self.dependencies = list(dependencies or [])


def parse_semver_major(version: str) -> int | None:
    """Extract the leading SemVer major integer from versions like '0.4', '1.0.0+import.13', or '2.0.0'."""
    match = re.match(r"^v?(\d+)\.(\d+)(?:\.(\d+))?(?:[+-].*)?$", (version or "").strip())
    return int(match.group(1)) if match else None


def is_major_version_bump(current_version: str, target_version: str) -> bool:
    """Return True iff both versions parse a SemVer major integer and target_major > current_major."""
    cur_major = parse_semver_major(current_version)
    tgt_major = parse_semver_major(target_version)
    return cur_major is not None and tgt_major is not None and tgt_major > cur_major


def recommend_next_version(current_version: str, bump: str = "patch") -> str:
    """Suggest the next immutable version string preserving +import.N or SemVer conventions."""
    stripped = current_version.strip()
    if bump == "major":
        major_num = parse_semver_major(stripped)
        if major_num is not None:
            return f"{major_num + 1}.0.0"

    import_match = re.match(r"^(.*?\+import\.)(\d+)$", stripped)
    if import_match:
        prefix, num = import_match.groups()
        return f"{prefix}{int(num) + 1}"

    semver_match = re.match(r"^(\d+)\.(\d+)\.(\d+)(.*)$", stripped)
    if semver_match:
        major, minor, patch, _suffix = semver_match.groups()
        if bump == "minor":
            return f"{major}.{int(minor) + 1}.0"
        return f"{major}.{minor}.{int(patch) + 1}"

    two_part = re.match(r"^(\d+)\.(\d+)$", stripped)
    if two_part:
        major, minor = two_part.groups()
        return f"{major}.{int(minor) + 1}"

    return f"{stripped}.1"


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
    major_rebuild: bool = False,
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

    patch, merged = compute_patch(baseline, normalized_draft, major_rebuild=major_rebuild)
    historical_codes = collect_historical_codes(data_dir, domain_id)
    manifest, parsed_docs = load_domain_corpus(data_dir, domain_id)
    gate_report = evaluate_structural_gate(
        baseline,
        patch,
        merged,
        historical_codes=historical_codes,
        allow_auto_downgrade=True,
        major_rebuild=major_rebuild,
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
        patch, merged = compute_patch(baseline, normalized_draft, major_rebuild=major_rebuild)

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


def _prune_excluded_codes_from_draft(
    draft: TopicDraftBundle,
    head_bundle: OntologyBundle,
    excluded_codes: list[str],
) -> TopicDraftBundle:
    """Return a pruned copy of `draft` removing `excluded_codes` (and orphaned evidence/notes/sources)."""
    excl_set = {c.strip() for c in excluded_codes if isinstance(c, str) and c.strip()}
    if not excl_set:
        return draft

    initial_patch, _ = compute_patch(head_bundle, draft)
    added_codes = {e.code for e in initial_patch.entries if e.op == "add"}
    non_added = sorted(excl_set - added_codes)
    if non_added:
        rep = GateReport(
            passed=False,
            checked_at=utc_now_iso(),
            baseline_version=head_bundle.version,
            error_count=len(non_added),
            warning_count=0,
            errors=[
                GateIssue(
                    rule_id="G04",
                    severity="error",
                    code=c,
                    message=f"编码 '{c}' 不属于本草稿新增词项，仅允许对新增词项取消勾选发版。",
                )
                for c in non_added
            ],
        )
        raise GateBlockedError(
            rep,
            f"仅允许取消勾选本草稿新增词项：{', '.join(non_added)}",
            excluded_codes=sorted(excl_set),
        )

    if added_codes and excl_set >= added_codes and len(initial_patch.entries) == len(added_codes):
        rep = GateReport(
            passed=False,
            checked_at=utc_now_iso(),
            baseline_version=head_bundle.version,
            error_count=1,
            warning_count=0,
            errors=[
                GateIssue(
                    rule_id="G01",
                    severity="error",
                    code=None,
                    message="已取消勾选全部新增词项，不能发布空变更版本；若整包不予采纳请使用「驳回草稿」。",
                )
            ],
        )
        raise GateBlockedError(
            rep,
            "已取消勾选全部新增词项，不能发布空变更版本；若整包不予采纳请使用「驳回草稿」。",
            excluded_codes=sorted(excl_set),
        )

    pruned_upserts: dict[str, list[dict[str, Any]]] = {}
    referenced_sids: set[str] = {s.id for s in head_bundle.sources}
    for group_k, items in draft.upserts.items():
        if not isinstance(items, list):
            continue
        kept_items: list[dict[str, Any]] = []
        for raw_item in items:
            if not isinstance(raw_item, dict):
                continue
            code = str(raw_item.get("code") or "").strip()
            if code in excl_set:
                continue
            kept_items.append(copy.deepcopy(raw_item))
            for ev in raw_item.get("evidence") or []:
                if isinstance(ev, dict) and ev.get("source_id"):
                    referenced_sids.add(str(ev["source_id"]).strip())
        if kept_items:
            pruned_upserts[group_k] = kept_items

    pruned_notes: dict[str, Any] | None = None
    if isinstance(draft.modeling_notes, dict):
        pruned_notes = copy.deepcopy(draft.modeling_notes)
        if isinstance(pruned_notes.get("terms"), dict):
            pruned_notes["terms"] = {
                k: v
                for k, v in pruned_notes["terms"].items()
                if str(k).strip() not in excl_set
            }
            for t_val in pruned_notes["terms"].values():
                if isinstance(t_val, dict):
                    for ev in t_val.get("evidence") or []:
                        if isinstance(ev, dict) and ev.get("source_id"):
                            referenced_sids.add(str(ev["source_id"]).strip())
        if isinstance(pruned_notes.get("dimension_mapping"), list):
            pruned_notes["dimension_mapping"] = [
                dm
                for dm in pruned_notes["dimension_mapping"]
                if not isinstance(dm, dict)
                or str(dm.get("target_code") or "").strip() not in excl_set
            ]
            for dm in pruned_notes["dimension_mapping"]:
                if isinstance(dm, dict) and dm.get("source_id"):
                    referenced_sids.add(str(dm["source_id"]).strip())
        if isinstance(pruned_notes.get("sources"), list) and referenced_sids:
            pruned_notes["sources"] = [
                ns
                for ns in pruned_notes["sources"]
                if not isinstance(ns, dict)
                or str(ns.get("id") or "").strip() in referenced_sids
            ]

    pruned_sources = (
        [s for s in draft.sources if s.id in referenced_sids]
        if referenced_sids
        else list(draft.sources)
    )

    return draft.model_copy(
        update={
            "upserts": pruned_upserts,
            "modeling_notes": pruned_notes,
            "sources": pruned_sources,
            "excluded_codes": sorted(excl_set),
        }
    )


def approve_and_release_draft(
    data_dir: Path,
    domain_id: str,
    draft_id: str,
    actor: ActorContext,
    new_version: str | None = None,
    review_comment: str = "",
    echarts_bundle_path: Path | None = None,
    excluded_codes: list[str] | None = None,
    major_rebuild: bool = False,
) -> dict[str, Any]:
    """Validate StructuralGate (with optional excluded_codes pruning or SemVer major_rebuild), write immutable release snapshot, update FTS5, commit and tag Git."""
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

    default_bump = "major" if major_rebuild else ("minor" if head_version.strip() == "0.0.0" else "patch")
    target_version = (new_version or "").strip() or recommend_next_version(
        head_version, bump=default_bump
    )
    if "/" in target_version or ".." in target_version:
        raise DraftConflictError(f"Invalid target version: {target_version!r}")
    if release_dir(data_dir, domain_id, target_version).exists():
        raise DraftConflictError(
            f"Release version {target_version!r} already exists for domain {domain_id!r}."
        )

    if major_rebuild and not is_major_version_bump(head_version, target_version):
        msg = (
            f"major_rebuild=True 仅允许在 SemVer 主版本号递增时启用"
            f"（当前 {head_version!r} -> {target_version!r} 未递增主版本号）。"
        )
        rep = GateReport(
            passed=False,
            checked_at=utc_now_iso(),
            baseline_version=head_version,
            error_count=1,
            warning_count=0,
            errors=[GateIssue(rule_id="G03", severity="error", code=None, message=msg)],
        )
        raise GateBlockedError(rep, msg)

    excl_list = [c.strip() for c in (excluded_codes or []) if isinstance(c, str) and c.strip()]
    excl_set = set(excl_list)
    effective_draft = (
        _prune_excluded_codes_from_draft(draft, head_bundle, excl_list)
        if excl_set
        else draft
    )

    patch, merged = compute_patch(head_bundle, effective_draft, major_rebuild=major_rebuild)
    historical_codes = collect_historical_codes(data_dir, domain_id)
    manifest_corpus, parsed_docs = load_domain_corpus(data_dir, domain_id)
    gate_report = evaluate_structural_gate(
        head_bundle,
        patch,
        merged,
        historical_codes=historical_codes,
        allow_auto_downgrade=False,
        major_rebuild=major_rebuild,
        package_codes=effective_draft.declared_upserted_codes(),
        modeling_notes=effective_draft.modeling_notes,
        literature_manifest=manifest_corpus,
        parsed_docs=parsed_docs,
    )
    if not gate_report.passed:
        if not excl_set:
            write_draft_artifacts(
                data_dir, domain_id, draft, patch=patch, gate_report=gate_report
            )
            raise GateBlockedError(gate_report)

        dependencies: list[dict[str, Any]] = []
        affected_codes_set: set[str] = set()
        for err in gate_report.errors:
            if err.code:
                affected_codes_set.add(err.code)
            missing_ref = err.details.get("missing_ref")
            if err.code and (missing_ref in excl_set or err.rule_id in ("G04", "G06")):
                dependencies.append(
                    {
                        "code": err.code,
                        "rule_id": err.rule_id,
                        "field": err.details.get("field"),
                        "depends_on": missing_ref,
                        "message": err.message,
                    }
                )
        affected_sorted = sorted(affected_codes_set)
        if affected_sorted:
            msg = (
                f"剔除词项 [{', '.join(sorted(excl_set))}] 会导致仍被勾选的关联词项 "
                f"[{', '.join(affected_sorted)}] 出现悬空引用或门禁违规，已阻断发版。"
                "请一并取消勾选受影响的关联词项，或恢复勾选被依赖的父级/端点词项。"
            )
        else:
            first_err = gate_report.errors[0].message if gate_report.errors else "结构门禁未通过"
            msg = f"剔除词项 [{', '.join(sorted(excl_set))}] 后结构门禁未通过：{first_err}"
        raise GateBlockedError(
            gate_report,
            msg,
            excluded_codes=sorted(excl_set),
            affected_codes=affected_sorted,
            dependencies=dependencies,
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
        "excluded_codes": sorted(excl_set),
        "major_rebuild": major_rebuild,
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
    if meta.get("is_cold_start_draft") and target_version != "0.0.0":
        from workbench.governance.store import write_domain_meta

        meta["is_cold_start_draft"] = False
        write_domain_meta(data_dir, domain_id, meta)
    sync_registry_for_domain(
        data_dir=data_dir,
        domain_id=domain_id,
        display_name=str(meta.get("display_name") or released_bundle.domain_name),
        owner=str(meta.get("owner") or actor.name),
        head_version=target_version,
    )

    released_draft = effective_draft.model_copy(
        update={
            "status": "approved_released",
            "review_comment": review_comment,
            "reviewed_by": actor.name,
            "reviewed_at": now,
            "released_version": target_version,
            "excluded_codes": sorted(excl_set),
        }
    )
    write_draft_artifacts(
        data_dir, domain_id, released_draft, patch=patch, gate_report=gate_report
    )

    rebuild_fts_index(data_dir, domain_id, released_bundle)
    from workbench.governance.module_review import record_release_module_maturity

    record_release_module_maturity(
        data_dir,
        domain_id,
        head_bundle=head_bundle,
        released_bundle=released_bundle,
        patch=patch,
        draft_id=draft_id,
        draft_module_reviews=released_draft.module_reviews,
        target_version=target_version,
        actor_name=actor.name,
    )
    append_review_event(
        data_dir,
        domain_id=domain_id,
        entity_type="release",
        entity_id=target_version,
        action="approved_released",
        actor=actor,
        comment=review_comment or f"Released {target_version} from draft {draft_id}",
        payload={"draft_id": draft_id, "parent_version": head_version, "major_rebuild": major_rebuild},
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
    for extra_rel in (
        f"domains/{domain_id}/literature-manifest.json",
        f"domains/{domain_id}/parsed",
    ):
        if (data_dir / extra_rel).exists():
            release_paths.append(extra_rel)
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
