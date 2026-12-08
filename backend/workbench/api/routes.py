"""FastAPI v1 endpoints for Governance, Plugin Host, and decoupled QA Engine."""

from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel, Field

from workbench.actor import ActorContext, get_actor_context
from workbench.config import WorkbenchSettings, get_settings
from workbench.governance.git_repo import list_domain_git_history
from workbench.governance.maturity_gaps import extract_factual_gaps, resolve_term_stages
from workbench.governance.release_service import (
    DraftConflictError,
    GateBlockedError,
    approve_and_release_draft,
    recommend_next_version,
    reject_draft,
    rebase_draft_to_head,
)
from workbench.governance.store import (
    append_review_event,
    create_proposal,
    domain_dir,
    get_sqlite_path,
    list_domains,
    list_drafts,
    list_gap_states,
    list_proposals,
    list_release_versions,
    list_review_events,
    read_domain_meta,
    read_draft_artifacts,
    read_maturity,
    read_release_atlas_html,
    read_release_bundle,
    read_release_manifest,
    read_release_ontology_json,
    read_release_rules,
    read_stage_mapping,
    update_proposal,
    upsert_gap_state,
    utc_now_iso,
    write_maturity,
)
from workbench.meta_schema.diff_engine import compute_patch
from workbench.meta_schema.html_compiler import compile_offline_atlas_html
from workbench.meta_schema.models import (
    ChangeProposal,
    MaturityCell,
    ProcessStageId,
)
from workbench.plugin_host.bundle_importer import (
    import_draft_from_bytes,
    import_draft_from_path,
    import_draft_from_payload,
)
from workbench.plugin_host.prompt_assembler import assemble_extraction_prompt
from workbench.qa_engine.graph_explorer import find_relation_paths, search_tbox
from workbench.qa_engine.tbox_qa import answer_tbox_question

router = APIRouter(prefix="/api/v1")

STAGE_COLUMNS: list[dict[str, str]] = [
    {"id": "recipe", "label": "实验与配方"},
    {"id": "process", "label": "工艺过程"},
    {"id": "characterize", "label": "表征与检测"},
    {"id": "quality", "label": "质量控制"},
]

MATURITY_LEVELS: dict[str, dict[str, str]] = {
    "0": {"label": "空", "color_hint": "light_gray_dashed"},
    "1": {"label": "草案 V0.x", "color_hint": "light_teal"},
    "2": {"label": "可审 V0.1+", "color_hint": "mid_green"},
    "3": {"label": "项目回流 V1", "color_hint": "dark_green"},
}


class MaturityUpdateRequest(BaseModel):
    level: Literal[0, 1, 2, 3] | None = None
    source_kind: Literal["seed_demo", "rule_derived", "owner_confirmed"] = "owner_confirmed"
    note: str = ""
    evidence_refs: list[str] = Field(default_factory=list)


class GapCreateRequest(BaseModel):
    gap_id: str | None = None
    stage: ProcessStageId | None = None
    target_code: str | None = None
    target_name: str = ""
    summary: str
    evidence_detail: str = ""
    confirmation_state: Literal[
        "unconfirmed", "owner_confirmed", "dismissed", "linked_proposal"
    ] = "owner_confirmed"


class GapPatchRequest(BaseModel):
    confirmation_state: Literal[
        "unconfirmed", "owner_confirmed", "dismissed", "linked_proposal"
    ] | None = None
    linked_proposal_id: str | None = None
    summary: str | None = None
    evidence_detail: str | None = None
    stage: ProcessStageId | None = None


class ProposalCreateRequest(BaseModel):
    proposal_id: str | None = None
    baseline_version: str | None = None
    target_code: str | None = None
    stage: ProcessStageId | None = None
    gap_id: str | None = None
    title: str
    rationale: str = ""
    proposed_change: dict[str, Any] = Field(default_factory=dict)


class ProposalUpdateRequest(BaseModel):
    status: Literal["open", "linked_draft", "resolved", "rejected"] | None = None
    review_comment: str | None = None


class RejectDraftRequest(BaseModel):
    comment: str = ""


class ApproveReleaseRequest(BaseModel):
    new_version: str | None = None
    review_comment: str = ""
    release_notes: str = ""


class QaRequest(BaseModel):
    question: str
    version: str | None = None


def _recommended_versions_list(head_version: str) -> list[str]:
    v_patch = recommend_next_version(head_version, bump="patch")
    v_minor = recommend_next_version(head_version, bump="minor")
    out = [v_patch]
    if v_minor != v_patch:
        out.append(v_minor)
    return out


def _format_search_hit(hit: dict[str, Any]) -> dict[str, Any]:
    ev_list = hit.get("evidence") or []
    quotes = [str(ev.get("quote")) for ev in ev_list if ev.get("quote")]
    dois = list(dict.fromkeys(str(ev.get("doi")) for ev in ev_list if ev.get("doi")))
    snippet = hit.get("definition") or hit.get("why_needed") or hit.get("source_note") or ""
    return {
        **hit,
        "evidence_quotes": quotes,
        "dois": dois,
        "snippet": snippet,
    }


def _ensure_domain_exists(data_dir: Path, domain_id: str) -> dict[str, Any]:
    try:
        return read_domain_meta(data_dir, domain_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/health")
def health(
    settings: WorkbenchSettings = Depends(get_settings),
    actor: ActorContext = Depends(get_actor_context),
) -> dict[str, Any]:
    return {
        "status": "ok",
        "data_dir": str(settings.data_dir),
        "data_dir_exists": settings.data_dir.exists(),
        "actor": actor.model_dump(),
        "llm_configured": bool(settings.llm_api_key and settings.llm_base_url),
    }


@router.get("/context")
def get_context(
    settings: WorkbenchSettings = Depends(get_settings),
    actor: ActorContext = Depends(get_actor_context),
) -> dict[str, Any]:
    domains = list_domains(settings.data_dir)
    enriched_domains = []
    for d in domains:
        did = d["id"]
        enriched_domains.append(
            {
                "id": did,
                "display_name": d.get("display_name") or did,
                "owner": d.get("owner") or actor.name,
                "head_version": d.get("head_version") or "",
                "release_versions": list_release_versions(settings.data_dir, did),
            }
        )
    return {
        "actor": {
            "id": actor.name,
            "name": actor.name,
            "email": actor.email,
            "role": actor.role,
        },
        "data_dir_name": settings.data_dir.name,
        "domains": enriched_domains,
    }


@router.get("/domains")
def get_domains(settings: WorkbenchSettings = Depends(get_settings)) -> dict[str, Any]:
    return {"domains": list_domains(settings.data_dir)}


@router.get("/domains/{domain_id}/bundle")
def get_domain_bundle(
    domain_id: str,
    version: str | None = Query(default=None),
    settings: WorkbenchSettings = Depends(get_settings),
) -> dict[str, Any]:
    meta = _ensure_domain_exists(settings.data_dir, domain_id)
    try:
        bundle = read_release_bundle(settings.data_dir, domain_id, version)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    spec = read_stage_mapping(settings.data_dir, domain_id)
    stage_mapping = resolve_term_stages(bundle, spec)
    stage_counts = {
        st: len(codes) for st, codes in stage_mapping.get("by_stage", {}).items()
    }
    manifest = read_release_manifest(settings.data_dir, domain_id, bundle.version)
    rules = read_release_rules(settings.data_dir, domain_id, bundle.version)
    if rules and not bundle.domain_rules:
        bundle = bundle.model_copy(update={"domain_rules": rules})

    head_ver = str(meta.get("head_version") or bundle.version)
    return {
        "domain_meta": meta,
        "head_version": head_ver,
        "recommended_next_version": recommend_next_version(head_ver),
        "releases": list_release_versions(settings.data_dir, domain_id),
        "bundle": bundle.model_dump(mode="json"),
        "stage_mapping": stage_mapping,
        "stage_assignments": stage_mapping.get("term_stages", {}),
        "stage_counts": stage_counts,
        "manifest": manifest,
    }


@router.get("/domains/{domain_id}/domain-rules")
def get_domain_rules(
    domain_id: str,
    version: str | None = Query(default=None),
    settings: WorkbenchSettings = Depends(get_settings),
) -> dict[str, Any]:
    _ensure_domain_exists(settings.data_dir, domain_id)
    try:
        bundle = read_release_bundle(settings.data_dir, domain_id, version)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    rules = read_release_rules(settings.data_dir, domain_id, bundle.version) or bundle.domain_rules
    prompt_preview = assemble_extraction_prompt(bundle, rules)
    return {
        "domain_id": domain_id,
        "version": bundle.version,
        "domain_rules": rules,
        "prompt_preview": prompt_preview,
    }


@router.get("/domains/{domain_id}/releases")
def get_domain_releases(
    domain_id: str,
    settings: WorkbenchSettings = Depends(get_settings),
) -> dict[str, Any]:
    meta = _ensure_domain_exists(settings.data_dir, domain_id)
    versions = list_release_versions(settings.data_dir, domain_id)
    releases: list[dict[str, Any]] = []
    for ver in versions:
        manifest = read_release_manifest(settings.data_dir, domain_id, ver) or {}
        releases.append({"version": ver, **manifest, "manifest": manifest})
    git_history = list_domain_git_history(settings.data_dir, domain_id)
    review_events = list_review_events(settings.data_dir, domain_id)
    head_ver = str(meta.get("head_version") or (versions[-1] if versions else "0.1.0"))
    return {
        "domain_id": domain_id,
        "head_version": meta.get("head_version"),
        "recommended_next_version": recommend_next_version(head_ver),
        "releases": releases,
        "review_events": review_events,
        "git_tags": [h.get("tag") for h in git_history if h.get("tag")],
        "git_history": git_history,
    }


@router.get("/domains/{domain_id}/releases/{version}/ontology.json")
def get_release_ontology_json(
    domain_id: str,
    version: str,
    download: bool = Query(default=False),
    settings: WorkbenchSettings = Depends(get_settings),
) -> Response:
    _ensure_domain_exists(settings.data_dir, domain_id)
    try:
        payload = read_release_ontology_json(settings.data_dir, domain_id, version)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    headers: dict[str, str] = {}
    if download:
        headers["Content-Disposition"] = (
            f'attachment; filename="{domain_id}-{version}-ontology.json"'
        )
    return JSONResponse(content=payload, headers=headers)


@router.get("/domains/{domain_id}/releases/{version}/atlas.html")
def get_release_atlas_html(
    domain_id: str,
    version: str,
    download: bool = Query(default=False),
    settings: WorkbenchSettings = Depends(get_settings),
) -> Response:
    _ensure_domain_exists(settings.data_dir, domain_id)
    html_text = read_release_atlas_html(settings.data_dir, domain_id, version)
    if html_text is None:
        try:
            bundle = read_release_bundle(settings.data_dir, domain_id, version)
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        html_text = compile_offline_atlas_html(
            bundle, echarts_js_path=settings.echarts_bundle_path
        )
    headers: dict[str, str] = {}
    if download:
        headers["Content-Disposition"] = (
            f'attachment; filename="{domain_id}-{version}-atlas.html"'
        )
    return HTMLResponse(content=html_text, headers=headers)


@router.get("/domains/{domain_id}/export-html")
def export_domain_html(
    domain_id: str,
    version: str | None = Query(default=None),
    draft_id: str | None = Query(default=None),
    download: bool = Query(default=True),
    settings: WorkbenchSettings = Depends(get_settings),
) -> Response:
    meta = _ensure_domain_exists(settings.data_dir, domain_id)
    if draft_id:
        return get_draft_atlas_html(domain_id, draft_id, download=download, settings=settings)
    target_version = version or str(meta.get("head_version") or "")
    return get_release_atlas_html(domain_id, target_version, download=download, settings=settings)


@router.get("/domains/{domain_id}/original-html")
def get_original_html(
    domain_id: str,
    settings: WorkbenchSettings = Depends(get_settings),
) -> Response:
    _ensure_domain_exists(settings.data_dir, domain_id)
    from workbench.governance.store import find_original_html_path

    html_path = find_original_html_path(settings.data_dir, domain_id)
    if html_path is None or not html_path.exists():
        raise HTTPException(
            status_code=404,
            detail=f"Original exhibit HTML not found for domain {domain_id!r}",
        )
    raw_bytes = html_path.read_bytes()
    return Response(content=raw_bytes, media_type="text/html; charset=utf-8")


@router.get("/domains/{domain_id}/stage-mapping")
def get_domain_stage_mapping(
    domain_id: str,
    version: str | None = Query(default=None),
    settings: WorkbenchSettings = Depends(get_settings),
) -> dict[str, Any]:
    _ensure_domain_exists(settings.data_dir, domain_id)
    bundle = read_release_bundle(settings.data_dir, domain_id, version)
    spec = read_stage_mapping(settings.data_dir, domain_id)
    return {
        "spec": spec.model_dump(mode="json"),
        "resolved": resolve_term_stages(bundle, spec),
    }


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
    empty_demo_note = ""
    for d in domains:
        did = d["id"]
        mat = read_maturity(settings.data_dir, did)
        cells[did] = {st: cell.model_dump(mode="json") for st, cell in mat.items()}
        if did == "alu" and mat.get("quality") and mat["quality"].level == 0:
            empty_demo_note = mat["quality"].note

    return {
        "rows": rows,
        "cols": STAGE_COLUMNS,
        "levels": {k: v["label"] for k, v in MATURITY_LEVELS.items()},
        "level_defs": MATURITY_LEVELS,
        "cells": cells,
        "empty_demo_note": empty_demo_note,
    }


@router.put("/domains/{domain_id}/maturity/{stage}")
def put_domain_maturity(
    domain_id: str,
    stage: ProcessStageId,
    body: MaturityUpdateRequest,
    settings: WorkbenchSettings = Depends(get_settings),
    actor: ActorContext = Depends(get_actor_context),
) -> dict[str, Any]:
    _ensure_domain_exists(settings.data_dir, domain_id)
    cells = read_maturity(settings.data_dir, domain_id)
    updated = MaturityCell(
        domain_id=domain_id,
        stage=stage,
        level=body.level,
        source_kind=body.source_kind,
        note=body.note,
        evidence_refs=body.evidence_refs,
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
        payload={"level": body.level, "source_kind": body.source_kind},
    )
    return {"cell": updated.model_dump(mode="json")}


@router.get("/domains/{domain_id}/gaps")
def get_domain_gaps(
    domain_id: str,
    version: str | None = Query(default=None),
    stage: ProcessStageId | None = Query(default=None),
    gap_type: str | None = Query(default=None),
    confirmation_state: str | None = Query(default=None),
    settings: WorkbenchSettings = Depends(get_settings),
) -> dict[str, Any]:
    _ensure_domain_exists(settings.data_dir, domain_id)
    bundle = read_release_bundle(settings.data_dir, domain_id, version)
    spec = read_stage_mapping(settings.data_dir, domain_id)
    gap_states = list_gap_states(settings.data_dir, domain_id)
    all_gaps = extract_factual_gaps(
        domain_dir(settings.data_dir, domain_id), bundle, spec, gap_states
    )

    filtered = all_gaps
    if stage is not None:
        filtered = [g for g in filtered if g.stage == stage]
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
        "counts_by_type": counts_by_type,
        "gaps": [g.model_dump(mode="json") for g in filtered],
    }


@router.post("/domains/{domain_id}/gaps", status_code=status.HTTP_201_CREATED)
def create_owner_gap(
    domain_id: str,
    body: GapCreateRequest,
    settings: WorkbenchSettings = Depends(get_settings),
    actor: ActorContext = Depends(get_actor_context),
) -> dict[str, Any]:
    _ensure_domain_exists(settings.data_dir, domain_id)
    gap_id = body.gap_id or f"gap:owner:{uuid.uuid4().hex[:10]}"
    saved = upsert_gap_state(
        settings.data_dir,
        domain_id,
        gap_id,
        {
            "gap_type": "owner_registered",
            "stage": body.stage,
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
    actor: ActorContext = Depends(get_actor_context),
) -> dict[str, Any]:
    _ensure_domain_exists(settings.data_dir, domain_id)
    bundle = read_release_bundle(settings.data_dir, domain_id)
    spec = read_stage_mapping(settings.data_dir, domain_id)
    existing_states = list_gap_states(settings.data_dir, domain_id)
    known = {
        g.gap_id: g
        for g in extract_factual_gaps(
            domain_dir(settings.data_dir, domain_id), bundle, spec, existing_states
        )
    }
    updates = body.model_dump(exclude_none=True)
    if gap_id in known and gap_id not in existing_states:
        g = known[gap_id]
        updates.setdefault("gap_type", g.gap_type)
        updates.setdefault("stage", g.stage)
        updates.setdefault("target_code", g.target_code)
        updates.setdefault("target_name", g.target_name)
        updates.setdefault("summary", g.summary)
        updates.setdefault("evidence_detail", g.evidence_detail)
    saved = upsert_gap_state(settings.data_dir, domain_id, gap_id, updates, actor)
    return {"gap": saved}


@router.get("/domains/{domain_id}/proposals")
def get_domain_proposals(
    domain_id: str,
    settings: WorkbenchSettings = Depends(get_settings),
) -> dict[str, Any]:
    _ensure_domain_exists(settings.data_dir, domain_id)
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
    meta = _ensure_domain_exists(settings.data_dir, domain_id)
    baseline_version = body.baseline_version or str(meta.get("head_version") or "")
    proposal = ChangeProposal(
        proposal_id=body.proposal_id or f"prop-{uuid.uuid4().hex[:10]}",
        domain_id=domain_id,
        baseline_version=baseline_version,
        target_code=body.target_code,
        stage=body.stage,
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
    actor: ActorContext = Depends(get_actor_context),
) -> dict[str, Any]:
    _ensure_domain_exists(settings.data_dir, domain_id)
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


@router.get("/domains/{domain_id}/drafts")
def get_domain_drafts(
    domain_id: str,
    settings: WorkbenchSettings = Depends(get_settings),
) -> dict[str, Any]:
    _ensure_domain_exists(settings.data_dir, domain_id)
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
    meta = _ensure_domain_exists(settings.data_dir, domain_id)
    try:
        draft, patch, gate_report = read_draft_artifacts(
            settings.data_dir, domain_id, draft_id
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    baseline = read_release_bundle(settings.data_dir, domain_id, draft.baseline_version)
    computed_patch, merged = compute_patch(baseline, draft)
    spec = read_stage_mapping(settings.data_dir, domain_id)
    head_ver = str(meta.get("head_version") or draft.baseline_version)
    stale = draft.baseline_version != head_ver and draft.status not in (
        "approved_released",
        "rejected",
    )
    return {
        "domain_id": domain_id,
        "head_version": head_ver,
        "needs_rebase": stale,
        "is_stale_baseline": stale,
        "recommended_versions": _recommended_versions_list(head_ver),
        "draft": draft.model_dump(mode="json"),
        "patch": (patch or computed_patch).model_dump(mode="json"),
        "gate_report": gate_report.model_dump(mode="json") if gate_report else None,
        "merged_bundle": merged.model_dump(mode="json"),
        "stage_mapping": resolve_term_stages(merged, spec),
    }


@router.get("/domains/{domain_id}/drafts/{draft_id}/atlas.html")
def get_draft_atlas_html(
    domain_id: str,
    draft_id: str,
    download: bool = Query(default=False),
    settings: WorkbenchSettings = Depends(get_settings),
) -> Response:
    _ensure_domain_exists(settings.data_dir, domain_id)
    try:
        draft, _, _ = read_draft_artifacts(settings.data_dir, domain_id, draft_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    baseline = read_release_bundle(settings.data_dir, domain_id, draft.baseline_version)
    _, merged = compute_patch(baseline, draft)
    preview_bundle = merged.model_copy(
        update={"version": f"{draft.baseline_version}+{draft.draft_label}"}
    )
    html_text = compile_offline_atlas_html(
        preview_bundle, echarts_js_path=settings.echarts_bundle_path
    )
    headers: dict[str, str] = {}
    if download:
        headers["Content-Disposition"] = (
            f'attachment; filename="{domain_id}-{draft_id}-atlas.html"'
        )
    return HTMLResponse(content=html_text, headers=headers)


@router.post("/domains/{domain_id}/drafts/import", status_code=status.HTTP_201_CREATED)
async def import_draft(
    domain_id: str,
    request: Request,
    settings: WorkbenchSettings = Depends(get_settings),
    actor: ActorContext = Depends(get_actor_context),
) -> dict[str, Any]:
    _ensure_domain_exists(settings.data_dir, domain_id)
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
    payload_out["recommended_versions"] = _recommended_versions_list(head_ver)
    payload_out["merged_bundle"] = merged.model_dump(mode="json")
    return payload_out


@router.post("/domains/{domain_id}/drafts/import-json", status_code=status.HTTP_201_CREATED)
async def import_draft_json_alias(
    domain_id: str,
    request: Request,
    settings: WorkbenchSettings = Depends(get_settings),
    actor: ActorContext = Depends(get_actor_context),
) -> dict[str, Any]:
    return await import_draft(domain_id=domain_id, request=request, settings=settings, actor=actor)


@router.post("/domains/{domain_id}/drafts/import-archive", status_code=status.HTTP_201_CREATED)
async def import_draft_archive_alias(
    domain_id: str,
    request: Request,
    settings: WorkbenchSettings = Depends(get_settings),
    actor: ActorContext = Depends(get_actor_context),
) -> dict[str, Any]:
    return await import_draft(domain_id=domain_id, request=request, settings=settings, actor=actor)


@router.post("/domains/{domain_id}/drafts/{draft_id}/reject")
def post_reject_draft(
    domain_id: str,
    draft_id: str,
    body: RejectDraftRequest,
    settings: WorkbenchSettings = Depends(get_settings),
    actor: ActorContext = Depends(get_actor_context),
) -> dict[str, Any]:
    _ensure_domain_exists(settings.data_dir, domain_id)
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
    _ensure_domain_exists(settings.data_dir, domain_id)
    try:
        result = rebase_draft_to_head(settings.data_dir, domain_id, draft_id, actor)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except DraftConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return result.model_dump(mode="json")


@router.post("/domains/{domain_id}/drafts/{draft_id}/approve-release")
def post_approve_release_draft(
    domain_id: str,
    draft_id: str,
    body: ApproveReleaseRequest = ApproveReleaseRequest(),
    settings: WorkbenchSettings = Depends(get_settings),
    actor: ActorContext = Depends(get_actor_context),
) -> dict[str, Any]:
    _ensure_domain_exists(settings.data_dir, domain_id)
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
        )
        res["git_commit"] = res.get("commit_sha")
        res["git_tag"] = res.get("tag")
        return res
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except DraftConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except GateBlockedError as exc:
        raise HTTPException(
            status_code=422,
            detail={
                "message": str(exc),
                "gate_report": exc.gate_report.model_dump(mode="json"),
            },
        ) from exc


@router.post("/domains/{domain_id}/drafts/{draft_id}/release")
def post_release_draft_alias(
    domain_id: str,
    draft_id: str,
    body: ApproveReleaseRequest = ApproveReleaseRequest(),
    settings: WorkbenchSettings = Depends(get_settings),
    actor: ActorContext = Depends(get_actor_context),
) -> dict[str, Any]:
    return post_approve_release_draft(
        domain_id=domain_id,
        draft_id=draft_id,
        body=body,
        settings=settings,
        actor=actor,
    )


@router.get("/domains/{domain_id}/search")
@router.get("/domains/{domain_id}/qa/search")
def get_domain_search(
    domain_id: str,
    q: str = Query(min_length=1),
    version: str | None = Query(default=None),
    limit: int = Query(default=30, ge=1, le=200),
    settings: WorkbenchSettings = Depends(get_settings),
) -> dict[str, Any]:
    _ensure_domain_exists(settings.data_dir, domain_id)
    bundle = read_release_bundle(settings.data_dir, domain_id, version)
    sqlite_path = get_sqlite_path(settings.data_dir)
    hits = [_format_search_hit(h) for h in search_tbox(sqlite_path, bundle, q, limit=limit)]
    return {
        "domain_id": domain_id,
        "version": bundle.version,
        "query": q,
        "total": len(hits),
        "hits": hits,
        "results": hits,
    }


@router.get("/domains/{domain_id}/paths")
@router.get("/domains/{domain_id}/qa/paths")
def get_domain_paths(
    domain_id: str,
    start_code: str = Query(...),
    target_code: str | None = Query(default=None),
    target_stage_or_kind: str | None = Query(default=None),
    target_stage: str | None = Query(default=None),
    max_hops: int = Query(default=5, ge=1, le=8),
    version: str | None = Query(default=None),
    settings: WorkbenchSettings = Depends(get_settings),
) -> dict[str, Any]:
    _ensure_domain_exists(settings.data_dir, domain_id)
    bundle = read_release_bundle(settings.data_dir, domain_id, version)
    stage_arg = target_stage_or_kind or target_stage
    raw_paths = find_relation_paths(
        bundle=bundle,
        start_code=start_code,
        target_code=target_code,
        target_stage_or_kind=stage_arg,
        max_hops=max_hops,
    )
    paths = [{**p, "steps": p.get("edges", [])} for p in raw_paths]
    return {
        "domain_id": domain_id,
        "version": bundle.version,
        "start_code": start_code,
        "target_code": target_code,
        "target_stage_or_kind": stage_arg,
        "paths": paths,
    }


@router.post("/domains/{domain_id}/qa")
@router.post("/domains/{domain_id}/qa/ask")
def post_domain_qa(
    domain_id: str,
    body: QaRequest,
    settings: WorkbenchSettings = Depends(get_settings),
) -> dict[str, Any]:
    _ensure_domain_exists(settings.data_dir, domain_id)
    bundle = read_release_bundle(settings.data_dir, domain_id, body.version)
    sqlite_path = get_sqlite_path(settings.data_dir)
    llm_config = {
        "llm_base_url": settings.llm_base_url,
        "llm_api_key": settings.llm_api_key,
        "llm_model": settings.llm_model,
    }
    res = answer_tbox_question(sqlite_path, bundle, body.question, llm_config=llm_config)
    term_loc_map: dict[str, str] = {}
    for t in res.get("matched_terms", []):
        evs = t.get("evidence") or []
        if evs and evs[0].get("location"):
            term_loc_map[t["code"]] = evs[0]["location"]
    for cit in res.get("citations", []):
        if "location" not in cit and cit.get("code") in term_loc_map:
            cit["location"] = term_loc_map[cit["code"]]
    return res


@router.get("/domains/{domain_id}/git-history")
def get_domain_git_history(
    domain_id: str,
    settings: WorkbenchSettings = Depends(get_settings),
) -> dict[str, Any]:
    _ensure_domain_exists(settings.data_dir, domain_id)
    return {
        "domain_id": domain_id,
        "history": list_domain_git_history(settings.data_dir, domain_id),
        "review_events": list_review_events(settings.data_dir, domain_id),
    }


@router.get("/domains/{domain_id}/prompt-preview")
def get_domain_prompt_preview(
    domain_id: str,
    version: str | None = Query(default=None),
    settings: WorkbenchSettings = Depends(get_settings),
) -> dict[str, Any]:
    _ensure_domain_exists(settings.data_dir, domain_id)
    bundle = read_release_bundle(settings.data_dir, domain_id, version)
    rules = read_release_rules(settings.data_dir, domain_id, bundle.version)
    prompt = assemble_extraction_prompt(bundle, rules)
    return {
        "domain_id": domain_id,
        "version": bundle.version,
        "prompt": prompt,
    }
