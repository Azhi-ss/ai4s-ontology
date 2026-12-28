"""Governance routes: maturity matrix/updates, gaps, proposals, draft imports, deprecations, rebase, and release."""

from __future__ import annotations

import json
import re
import uuid
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status

from workbench.actor import ActorContext, get_actor_context, require_admin
from workbench.api.common import ensure_domain_exists, recommended_versions_list
from workbench.api.governance_schemas import (
    MATURITY_LEVELS,
    STAGE_COLUMNS,
    ApproveReleaseRequest,
    DeprecationDecisionsRequest,
    DraftModuleReviewRequest,
    GapCreateRequest,
    GapPatchRequest,
    MaturityUpdateRequest,
    ProposalCreateRequest,
    ProposalUpdateRequest,
    RejectDraftRequest,
)
from workbench.config import WorkbenchSettings, get_settings
from workbench.governance.maturity_gaps import (
    count_actionable_gaps,
    extract_factual_gaps,
    resolve_term_stages,
)
from workbench.governance.module_review import (
    ModuleReviewStatus,
    compute_domain_module_maturity,
    compute_draft_module_summary,
    draft_target_ref,
    release_target_ref,
    upsert_domain_module_review,
)
from workbench.governance.release_service import (
    DraftConflictError,
    GateBlockedError,
    approve_and_release_draft,
    rebase_draft_to_head,
    reject_draft,
    submit_or_update_draft,
)
from workbench.governance.store import (
    append_review_event,
    create_proposal,
    domain_dir,
    list_domains,
    list_drafts,
    list_gap_states,
    list_proposals,
    read_domain_meta,
    read_draft_artifacts,
    read_maturity,
    read_release_bundle,
    read_stage_mapping,
    update_proposal,
    upsert_gap_state,
    utc_now_iso,
    write_maturity,
)
from workbench.meta_schema.atlas_v1 import normalize_module_id, require_valid_module_id
from workbench.meta_schema.diff_engine import compute_patch
from workbench.meta_schema.models import (
    ChangeProposal,
    DeprecationDecision,
    MaturityCell,
    ProcessStageId,
)
from workbench.plugin_host.bundle_importer import (
    import_draft_from_bytes,
    import_draft_from_path,
    import_draft_from_payload,
)

router = APIRouter()


@router.get("/maturity-matrix")
def get_maturity_matrix(
    settings: WorkbenchSettings = Depends(get_settings),
) -> dict[str, Any]:
    domains = list_domains(settings.data_dir)
    rows = [
        {
            "id": d["id"],
            "label": d.get("display_name") or d["id"],
            "head_version": d.get("head_version"),
            "owner": d.get("owner"),
            "counts": d.get("counts", {}),
        }
        for d in domains
    ]
    cells: dict[str, dict[str, Any]] = {}
    empty_notes: list[str] = []
    for d in domains:
        did = d["id"]
        mat = read_maturity(settings.data_dir, did)
        cells[did] = {st: cell.model_dump(mode="json") for st, cell in mat.items()}
        for cell in mat.values():
            if cell.level == 0 and cell.source_kind == "seed_demo" and cell.note:
                empty_notes.append(cell.note)

    return {
        "rows": rows,
        "cols": STAGE_COLUMNS,
        "levels": {k: v["label"] for k, v in MATURITY_LEVELS.items()},
        "level_defs": MATURITY_LEVELS,
        "cells": cells,
        "empty_demo_note": "；".join(dict.fromkeys(empty_notes)),
    }


@router.put("/domains/{domain_id}/maturity/{stage}")
def put_domain_maturity(
    domain_id: str,
    stage: ProcessStageId,
    body: MaturityUpdateRequest,
    settings: WorkbenchSettings = Depends(get_settings),
    actor: ActorContext = Depends(require_admin),
) -> dict[str, Any]:
    ensure_domain_exists(settings.data_dir, domain_id)
    cleaned_refs = [ref.strip() for ref in body.evidence_refs if ref and ref.strip()]
    if body.source_kind == "owner_confirmed" and body.level is not None and not cleaned_refs:
        raise HTTPException(
            status_code=422,
            detail="ADR 0007 requires non-empty evidence_refs for owner_confirmed maturity assessment.",
        )

    cells = read_maturity(settings.data_dir, domain_id)
    updated = MaturityCell(
        domain_id=domain_id,
        stage=stage,
        level=body.level,
        source_kind=body.source_kind,
        note=body.note,
        evidence_refs=cleaned_refs,
        updated_by=actor.name,
        updated_at=utc_now_iso(),
    )
    cells[stage] = updated
    write_maturity(settings.data_dir, domain_id, cells)
    append_review_event(
        settings.data_dir,
        domain_id=domain_id,
        entity_type="maturity",
        entity_id=f"{domain_id}:{stage}",
        action="updated",
        actor=actor,
        comment=body.note,
        payload={
            "level": body.level,
            "source_kind": body.source_kind,
            "evidence_refs": cleaned_refs,
        },
    )
    return {"cell": updated.model_dump(mode="json")}


@router.get("/domains/{domain_id}/gaps")
def get_domain_gaps(
    domain_id: str,
    version: str | None = Query(default=None),
    stage: ProcessStageId | None = Query(default=None),
    module_id: str | None = Query(default=None),
    gap_type: str | None = Query(default=None),
    confirmation_state: str | None = Query(default=None),
    settings: WorkbenchSettings = Depends(get_settings),
) -> dict[str, Any]:
    ensure_domain_exists(settings.data_dir, domain_id)
    bundle = read_release_bundle(settings.data_dir, domain_id, version)
    spec = read_stage_mapping(settings.data_dir, domain_id)
    gap_states = list_gap_states(settings.data_dir, domain_id)
    all_gaps = extract_factual_gaps(
        domain_dir(settings.data_dir, domain_id), bundle, spec, gap_states
    )

    filtered = all_gaps
    if stage is not None:
        filtered = [g for g in filtered if g.stage == stage]
    if module_id is not None and module_id.strip():
        norm_mid = normalize_module_id(module_id) or module_id.strip()
        filtered = [g for g in filtered if g.module_id == norm_mid]
    if gap_type is not None:
        filtered = [g for g in filtered if g.gap_type == gap_type]
    if confirmation_state is not None:
        filtered = [g for g in filtered if g.confirmation_state == confirmation_state]

    counts_by_type: dict[str, int] = {}
    for g in all_gaps:
        counts_by_type[g.gap_type] = counts_by_type.get(g.gap_type, 0) + 1

    return {
        "domain_id": domain_id,
        "version": bundle.version,
        "total": len(all_gaps),
        "actionable_count": count_actionable_gaps(all_gaps),
        "counts_by_type": counts_by_type,
        "gaps": [g.model_dump(mode="json") for g in filtered],
    }


@router.post("/domains/{domain_id}/gaps", status_code=status.HTTP_201_CREATED)
def create_owner_gap(
    domain_id: str,
    body: GapCreateRequest,
    settings: WorkbenchSettings = Depends(get_settings),
    actor: ActorContext = Depends(require_admin),
) -> dict[str, Any]:
    ensure_domain_exists(settings.data_dir, domain_id)
    gap_id = body.gap_id or f"gap:owner:{uuid.uuid4().hex[:10]}"
    norm_mid: str | None = None
    if body.module_id and body.module_id.strip():
        try:
            norm_mid = require_valid_module_id(body.module_id)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    saved = upsert_gap_state(
        settings.data_dir,
        domain_id,
        gap_id,
        {
            "gap_type": "owner_registered",
            "stage": body.stage,
            "module_id": norm_mid,
            "target_code": body.target_code,
            "target_name": body.target_name,
            "summary": body.summary,
            "evidence_detail": body.evidence_detail,
            "confirmation_state": body.confirmation_state,
        },
        actor,
    )
    return {"gap": saved}


@router.patch("/domains/{domain_id}/gaps/{gap_id}")
def patch_gap_state(
    domain_id: str,
    gap_id: str,
    body: GapPatchRequest,
    settings: WorkbenchSettings = Depends(get_settings),
    actor: ActorContext = Depends(require_admin),
) -> dict[str, Any]:
    ensure_domain_exists(settings.data_dir, domain_id)
    bundle = read_release_bundle(settings.data_dir, domain_id)
    spec = read_stage_mapping(settings.data_dir, domain_id)
    existing_states = list_gap_states(settings.data_dir, domain_id)
    known = {
        g.gap_id: g
        for g in extract_factual_gaps(
            domain_dir(settings.data_dir, domain_id), bundle, spec, existing_states
        )
    }
    updates = body.model_dump(exclude_none=True, exclude={"cascade_close_proposal"})
    if "module_id" in updates and str(updates["module_id"]).strip():
        try:
            updates["module_id"] = require_valid_module_id(str(updates["module_id"]))
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    rollback_proposal: tuple[str, str, str | None] | None = None
    if body.confirmation_state == "dismissed":
        existing_row = existing_states.get(gap_id) or {}
        known_gap = known.get(gap_id)
        linked_pid = existing_row.get("linked_proposal_id") or (
            known_gap.linked_proposal_id if known_gap else None
        )
        if linked_pid:
            proposals_map = {
                p.proposal_id: p for p in list_proposals(settings.data_dir, domain_id)
            }
            linked_prop = proposals_map.get(str(linked_pid))
            if linked_prop and linked_prop.status in ("open", "linked_draft"):
                if not body.cascade_close_proposal:
                    raise HTTPException(
                        status_code=409,
                        detail={
                            "code": "linked_proposal_active",
                            "message": (
                                f"该缺口已关联待处理提案 {linked_prop.proposal_id}"
                                f"（{linked_prop.status}），请确认是否同步关闭提案后再忽略。"
                            ),
                            "proposal_id": linked_prop.proposal_id,
                            "proposal_status": linked_prop.status,
                        },
                    )
                prev_status = linked_prop.status
                prev_comment = linked_prop.review_comment
                update_proposal(
                    settings.data_dir,
                    domain_id,
                    linked_prop.proposal_id,
                    status="rejected",
                    review_comment=f"随关联缺口 {gap_id} 忽略而同步关闭",
                    actor=actor,
                )
                rollback_proposal = (linked_prop.proposal_id, prev_status, prev_comment)
    try:
        if gap_id in known and gap_id not in existing_states:
            g = known[gap_id]
            updates.setdefault("gap_type", g.gap_type)
            updates.setdefault("stage", g.stage)
            updates.setdefault("module_id", g.module_id)
            updates.setdefault("target_code", g.target_code)
            updates.setdefault("target_name", g.target_name)
            updates.setdefault("summary", g.summary)
            updates.setdefault("evidence_detail", g.evidence_detail)
        saved = upsert_gap_state(settings.data_dir, domain_id, gap_id, updates, actor)
    except Exception:
        if rollback_proposal is not None:
            rb_pid, rb_status, rb_comment = rollback_proposal
            update_proposal(
                settings.data_dir,
                domain_id,
                rb_pid,
                status=rb_status,
                review_comment=rb_comment,
                actor=actor,
                replace_review_comment=True,
            )
        raise
    return {"gap": saved}


@router.get("/domains/{domain_id}/proposals")
def get_domain_proposals(
    domain_id: str,
    settings: WorkbenchSettings = Depends(get_settings),
) -> dict[str, Any]:
    ensure_domain_exists(settings.data_dir, domain_id)
    items = list_proposals(settings.data_dir, domain_id)
    return {
        "domain_id": domain_id,
        "proposals": [p.model_dump(mode="json") for p in items],
    }


@router.post("/domains/{domain_id}/proposals", status_code=status.HTTP_201_CREATED)
def post_domain_proposal(
    domain_id: str,
    body: ProposalCreateRequest,
    settings: WorkbenchSettings = Depends(get_settings),
    actor: ActorContext = Depends(get_actor_context),
) -> dict[str, Any]:
    meta = ensure_domain_exists(settings.data_dir, domain_id)
    baseline_version = body.baseline_version or str(meta.get("head_version") or "")
    norm_mid: str | None = None
    if body.module_id and body.module_id.strip():
        try:
            norm_mid = require_valid_module_id(body.module_id)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    proposal = ChangeProposal(
        proposal_id=body.proposal_id or f"prop-{uuid.uuid4().hex[:10]}",
        domain_id=domain_id,
        baseline_version=baseline_version,
        target_code=body.target_code,
        stage=body.stage,
        module_id=norm_mid,
        gap_id=body.gap_id,
        title=body.title,
        rationale=body.rationale,
        proposed_change=body.proposed_change,
        status="open",
        proposed_by=actor.name,
        created_at=utc_now_iso(),
    )
    saved = create_proposal(settings.data_dir, proposal, actor)
    return {"proposal": saved.model_dump(mode="json")}


@router.patch("/domains/{domain_id}/proposals/{proposal_id}")
def patch_domain_proposal(
    domain_id: str,
    proposal_id: str,
    body: ProposalUpdateRequest,
    settings: WorkbenchSettings = Depends(get_settings),
    actor: ActorContext = Depends(require_admin),
) -> dict[str, Any]:
    ensure_domain_exists(settings.data_dir, domain_id)
    try:
        updated = update_proposal(
            settings.data_dir,
            domain_id,
            proposal_id,
            status=body.status,
            review_comment=body.review_comment,
            actor=actor,
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"proposal": updated.model_dump(mode="json")}


def _build_draft_detail_payload(
    data_dir: Path,
    domain_id: str,
    draft_id: str,
) -> dict[str, Any]:
    meta = ensure_domain_exists(data_dir, domain_id)
    draft, patch, gate_report = read_draft_artifacts(data_dir, domain_id, draft_id)
    head_ver = str(meta.get("head_version") or draft.baseline_version)
    try:
        baseline = read_release_bundle(data_dir, domain_id, draft.baseline_version)
    except FileNotFoundError:
        baseline = read_release_bundle(data_dir, domain_id, head_ver)
    computed_patch, merged = compute_patch(baseline, draft)
    effective_patch = patch or computed_patch
    spec = read_stage_mapping(data_dir, domain_id)
    stale = draft.baseline_version != head_ver and draft.status not in (
        "approved_released",
        "rejected",
    )
    module_summary, code_to_module = compute_draft_module_summary(
        data_dir,
        domain_id,
        baseline,
        merged,
        effective_patch,
        draft.module_reviews,
        draft_id=draft_id,
    )
    return {
        "domain_id": domain_id,
        "head_version": head_ver,
        "needs_rebase": stale,
        "is_stale_baseline": stale,
        "recommended_versions": recommended_versions_list(head_ver),
        "draft": draft.model_dump(mode="json"),
        "patch": effective_patch.model_dump(mode="json"),
        "gate_report": gate_report.model_dump(mode="json") if gate_report else None,
        "merged_bundle": merged.model_dump(mode="json"),
        "stage_mapping": resolve_term_stages(merged, spec),
        "module_summary": module_summary,
        "code_to_module": code_to_module,
    }


@router.get("/domains/{domain_id}/drafts")
def get_domain_drafts(
    domain_id: str,
    settings: WorkbenchSettings = Depends(get_settings),
) -> dict[str, Any]:
    ensure_domain_exists(settings.data_dir, domain_id)
    drafts = list_drafts(settings.data_dir, domain_id)
    enriched: list[dict[str, Any]] = []
    for d in drafts:
        _, patch, gate = read_draft_artifacts(settings.data_dir, domain_id, d.draft_id)
        enriched.append(
            {
                **d.model_dump(mode="json"),
                "patch_entry_count": len(patch.entries) if patch else 0,
                "gate_passed": gate.passed if gate else None,
                "error_count": gate.error_count if gate else 0,
                "warning_count": gate.warning_count if gate else 0,
                "gate_error_count": gate.error_count if gate else 0,
                "gate_warning_count": gate.warning_count if gate else 0,
            }
        )
    return {"domain_id": domain_id, "drafts": enriched}


@router.get("/domains/{domain_id}/drafts/{draft_id}")
def get_draft_detail(
    domain_id: str,
    draft_id: str,
    settings: WorkbenchSettings = Depends(get_settings),
) -> dict[str, Any]:
    try:
        return _build_draft_detail_payload(settings.data_dir, domain_id, draft_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/domains/{domain_id}/drafts/import", status_code=status.HTTP_201_CREATED)
@router.post("/domains/{domain_id}/drafts/import-json", status_code=status.HTTP_201_CREATED)
@router.post("/domains/{domain_id}/drafts/import-archive", status_code=status.HTTP_201_CREATED)
async def import_draft(
    domain_id: str,
    request: Request,
    settings: WorkbenchSettings = Depends(get_settings),
    actor: ActorContext = Depends(get_actor_context),
) -> dict[str, Any]:
    ensure_domain_exists(settings.data_dir, domain_id)
    content_type = request.headers.get("content-type", "").lower()

    try:
        if "multipart/form-data" in content_type:
            form = await request.form()
            upload = form.get("file")
            if upload is None or not hasattr(upload, "read"):
                raise HTTPException(status_code=400, detail="Missing uploaded 'file' in form data")
            raw_bytes = await upload.read()
            filename = getattr(upload, "filename", None) or "draft.json"
            import_mode = form.get("import_mode")
            result = import_draft_from_bytes(
                data_dir=settings.data_dir,
                domain_id=domain_id,
                filename=str(filename),
                content=raw_bytes,
                actor=actor,
                import_mode=str(import_mode) if import_mode else None,  # type: ignore[arg-type]
                draft_id=str(form.get("draft_id")) if form.get("draft_id") else None,
                title=str(form.get("title")) if form.get("title") else None,
                draft_label=str(form.get("draft_label")) if form.get("draft_label") else None,
            )
        else:
            body = await request.json()
            if not isinstance(body, dict):
                raise HTTPException(status_code=400, detail="JSON body must be an object")
            import_mode = body.get("import_mode")
            if body.get("source_path"):
                result = import_draft_from_path(
                    data_dir=settings.data_dir,
                    domain_id=domain_id,
                    source_path=Path(str(body["source_path"])),
                    actor=actor,
                    import_mode=import_mode,
                    draft_id=body.get("draft_id"),
                    title=body.get("title"),
                    draft_label=body.get("draft_label"),
                )
            else:
                payload = body.get("payload") if isinstance(body.get("payload"), dict) else body
                result = import_draft_from_payload(
                    data_dir=settings.data_dir,
                    domain_id=domain_id,
                    payload=payload,
                    actor=actor,
                    import_mode=import_mode,
                    draft_id=body.get("draft_id"),
                    title=body.get("title"),
                    draft_label=body.get("draft_label"),
                )
    except GateBlockedError as exc:
        raise HTTPException(
            status_code=422,
            detail={
                "message": str(exc),
                "gate_report": exc.gate_report.model_dump(mode="json"),
            },
        ) from exc
    except (FileNotFoundError, ValueError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    payload_out = result.model_dump(mode="json")
    meta = read_domain_meta(settings.data_dir, domain_id)
    head_ver = str(meta.get("head_version") or result.draft.baseline_version)
    baseline = read_release_bundle(settings.data_dir, domain_id, result.draft.baseline_version)
    _, merged = compute_patch(baseline, result.draft)
    stale = result.draft.baseline_version != head_ver and result.draft.status not in (
        "approved_released",
        "rejected",
    )
    payload_out["is_stale_baseline"] = stale
    payload_out["recommended_versions"] = recommended_versions_list(head_ver)
    payload_out["merged_bundle"] = merged.model_dump(mode="json")
    return payload_out


@router.patch("/domains/{domain_id}/drafts/{draft_id}/deprecations")
def patch_draft_deprecations(
    domain_id: str,
    draft_id: str,
    body: DeprecationDecisionsRequest,
    settings: WorkbenchSettings = Depends(get_settings),
    actor: ActorContext = Depends(get_actor_context),
) -> dict[str, Any]:
    ensure_domain_exists(settings.data_dir, domain_id)
    try:
        draft, _, _ = read_draft_artifacts(settings.data_dir, domain_id, draft_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if draft.status in ("approved_released", "rejected"):
        raise HTTPException(
            status_code=409,
            detail=f"Draft {draft_id!r} with status {draft.status!r} cannot be modified.",
        )

    merged_decisions = {**draft.deprecation_decisions, **body.decisions}
    updated_draft = draft.model_copy(update={"deprecation_decisions": merged_decisions})
    submit_or_update_draft(settings.data_dir, domain_id, updated_draft, actor)
    return _build_draft_detail_payload(settings.data_dir, domain_id, draft_id)


_SAFE_DOMAIN_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
_SAFE_DRAFT_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")


@router.patch("/domains/{domain_id}/drafts/{draft_id}/module-reviews/{module_id}")
def patch_draft_module_review(
    domain_id: str,
    draft_id: str,
    module_id: str,
    body: DraftModuleReviewRequest,
    settings: WorkbenchSettings = Depends(get_settings),
    actor: ActorContext = Depends(require_admin),
) -> dict[str, Any]:
    """Record an admin/domain expert's per-module partition sign-off on a pending draft (OW-35)."""
    if not _SAFE_DOMAIN_ID_RE.fullmatch(domain_id or ""):
        raise HTTPException(status_code=422, detail=f"非法的领域标识：{domain_id!r}")
    if not _SAFE_DRAFT_ID_RE.fullmatch(draft_id or ""):
        raise HTTPException(status_code=422, detail=f"非法的草稿标识：{draft_id!r}")
    try:
        mid = require_valid_module_id(module_id)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    ensure_domain_exists(settings.data_dir, domain_id)
    try:
        draft, patch, gate = read_draft_artifacts(settings.data_dir, domain_id, draft_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if draft.status in ("approved_released", "rejected"):
        raise HTTPException(status_code=409, detail=f"草稿 {draft_id!r} 已终结（{draft.status}），不可修改分区审定状态。")
    now = utc_now_iso()
    next_reviews = dict(draft.module_reviews or {})
    next_reviews[mid] = {
        "module_id": mid,
        "status": body.status,
        "reviewer": actor.name,
        "comment": body.comment.strip(),
        "updated_at": now,
    }
    updated_draft = draft.model_copy(update={"module_reviews": next_reviews})
    from workbench.governance.store import write_draft_artifacts

    write_draft_artifacts(settings.data_dir, domain_id, updated_draft, patch=patch, gate_report=gate)
    upsert_domain_module_review(
        settings.data_dir,
        domain_id,
        mid,
        target_ref=draft_target_ref(draft_id),
        version=draft.baseline_version,
        status=body.status,
        reviewer=actor.name,
        comment=body.comment.strip(),
        maturity_label=body.maturity_label.strip(),
    )
    append_review_event(
        settings.data_dir,
        domain_id=domain_id,
        entity_type="draft_module_review",
        entity_id=f"{draft_id}:{mid}",
        action=body.status,
        actor=actor,
        comment=body.comment.strip() or f"{mid} 分区标记为 {body.status}",
        payload={"draft_id": draft_id, "module_id": mid, "status": body.status},
    )
    return _build_draft_detail_payload(settings.data_dir, domain_id, draft_id)


@router.get("/domains/{domain_id}/module-maturity")
def get_domain_module_maturity_route(
    domain_id: str,
    version: str | None = Query(default=None),
    settings: WorkbenchSettings = Depends(get_settings),
) -> dict[str, Any]:
    """Return version-isolated M1–M8 per-module partition maturity and cross-partition edge stats."""
    ensure_domain_exists(settings.data_dir, domain_id)
    bundle = read_release_bundle(settings.data_dir, domain_id, version)
    rows, cross_edges = compute_domain_module_maturity(settings.data_dir, domain_id, bundle)
    return {
        "domain_id": domain_id,
        "version": bundle.version,
        "cross_module_edge_count": cross_edges,
        "modules": rows,
    }


@router.put("/domains/{domain_id}/module-maturity/{module_id}")
def put_domain_module_maturity_route(
    domain_id: str,
    module_id: str,
    body: DraftModuleReviewRequest,
    version: str | None = Query(default=None),
    settings: WorkbenchSettings = Depends(get_settings),
    actor: ActorContext = Depends(require_admin),
) -> dict[str, Any]:
    """Persist version-isolated expert review & maturity sign-off for one M1–M8 partition."""
    if not _SAFE_DOMAIN_ID_RE.fullmatch(domain_id or ""):
        raise HTTPException(status_code=422, detail=f"非法的领域标识：{domain_id!r}")
    meta = ensure_domain_exists(settings.data_dir, domain_id)
    try:
        mid = require_valid_module_id(module_id)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    target_ver = (version or "").strip() or str(meta.get("head_version") or "")
    bundle = read_release_bundle(settings.data_dir, domain_id, target_ver or None)
    saved = upsert_domain_module_review(
        settings.data_dir,
        domain_id,
        mid,
        target_ref=release_target_ref(bundle.version),
        version=bundle.version,
        status=body.status,
        reviewer=actor.name,
        comment=body.comment.strip(),
        maturity_label=body.maturity_label.strip(),
    )
    return {"module_review": saved}


@router.post("/domains/{domain_id}/drafts/{draft_id}/reject")
def post_reject_draft(
    domain_id: str,
    draft_id: str,
    body: RejectDraftRequest,
    settings: WorkbenchSettings = Depends(get_settings),
    actor: ActorContext = Depends(require_admin),
) -> dict[str, Any]:
    ensure_domain_exists(settings.data_dir, domain_id)
    try:
        updated = reject_draft(
            settings.data_dir, domain_id, draft_id, body.comment, actor
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except DraftConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"draft": updated.model_dump(mode="json")}


@router.post("/domains/{domain_id}/drafts/{draft_id}/rebase")
def post_rebase_draft(
    domain_id: str,
    draft_id: str,
    settings: WorkbenchSettings = Depends(get_settings),
    actor: ActorContext = Depends(get_actor_context),
) -> dict[str, Any]:
    ensure_domain_exists(settings.data_dir, domain_id)
    try:
        result = rebase_draft_to_head(settings.data_dir, domain_id, draft_id, actor)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except DraftConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return result.model_dump(mode="json")


@router.post("/domains/{domain_id}/drafts/{draft_id}/approve-release")
@router.post("/domains/{domain_id}/drafts/{draft_id}/release")
def post_approve_release_draft(
    domain_id: str,
    draft_id: str,
    body: ApproveReleaseRequest = ApproveReleaseRequest(),
    settings: WorkbenchSettings = Depends(get_settings),
    actor: ActorContext = Depends(require_admin),
) -> dict[str, Any]:
    ensure_domain_exists(settings.data_dir, domain_id)
    comment = (body.release_notes or body.review_comment).strip()
    try:
        res = approve_and_release_draft(
            data_dir=settings.data_dir,
            domain_id=domain_id,
            draft_id=draft_id,
            actor=actor,
            new_version=body.new_version,
            review_comment=comment,
            echarts_bundle_path=settings.echarts_bundle_path,
            excluded_codes=body.excluded_codes,
            major_rebuild=body.major_rebuild,
        )
        res["git_commit"] = res.get("commit_sha")
        res["git_tag"] = res.get("tag")
        res["excluded_codes"] = list(body.excluded_codes or [])
        return res
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except DraftConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except GateBlockedError as exc:
        raise HTTPException(
            status_code=422,
            detail={
                "code": (
                    "excluded_terms_dependency_conflict"
                    if exc.excluded_codes
                    else "structural_gate_blocked"
                ),
                "message": str(exc),
                "excluded_codes": exc.excluded_codes,
                "affected_codes": exc.affected_codes,
                "dependencies": exc.dependencies,
                "gate_report": exc.gate_report.model_dump(mode="json"),
            },
        ) from exc
