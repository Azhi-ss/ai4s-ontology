"""Registry, bundle, release snapshot, exhibit HTML, and prompt-preview routes."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse

from workbench.actor import ActorContext, get_actor_context, resolve_optional_actor
from workbench.api.common import attachment_headers, ensure_domain_exists
from workbench.config import WorkbenchSettings, get_settings
from workbench.governance.git_repo import list_domain_git_history
from workbench.governance.maturity_gaps import resolve_term_stages
from workbench.governance.release_service import recommend_next_version
from workbench.governance.store import (
    get_db_connection,
    init_sqlite_db,
    list_domains,
    list_release_versions,
    list_review_events,
    read_draft_artifacts,
    read_release_atlas_html,
    read_release_bundle,
    read_release_manifest,
    read_release_ontology_json,
    read_release_rules,
    read_stage_mapping,
)
from workbench.governance.atlas_coverage import (
    classify_domain_release_modules,
    load_panorama_coverage,
)
from workbench.governance.module_review import compute_domain_module_maturity
from workbench.meta_schema.diff_engine import compute_patch
from workbench.meta_schema.html_compiler import compile_offline_atlas_html
from workbench.plugin_host.prompt_assembler import assemble_extraction_prompt

router = APIRouter()


@router.get("/health")
def health(
    request: Request,
    settings: WorkbenchSettings = Depends(get_settings),
) -> dict[str, Any]:
    actor = resolve_optional_actor(request, settings)
    if settings.auth_enabled and actor is None:
        return {"status": "ok", "auth_enabled": True}
    return {
        "status": "ok",
        "data_dir": str(settings.data_dir),
        "data_dir_exists": settings.data_dir.exists(),
        "actor": actor.model_dump() if actor else None,
        "llm_configured": bool(settings.llm_api_key and settings.llm_base_url),
        "auth_enabled": settings.auth_enabled,
    }


_PENDING_DRAFT_STATUSES = frozenset({"draft_for_audit", "needs_rebase"})


def _count_pending_releases_by_domain(
    data_dir: Path, domain_ids: list[str]
) -> dict[str, int]:
    """Compute lightweight open-proposal + pending-draft counts per domain without running git."""
    counts: dict[str, int] = {did: 0 for did in domain_ids}
    if not domain_ids or not data_dir.exists():
        return counts

    sqlite_path = data_dir / ".workbench" / "state.sqlite3"
    if sqlite_path.is_file():
        init_sqlite_db(data_dir)
        with get_db_connection(sqlite_path) as conn:
            rows = conn.execute(
                "SELECT domain_id, COUNT(*) AS cnt FROM proposals "
                "WHERE status IN ('open', 'linked_draft') GROUP BY domain_id"
            ).fetchall()
        for row in rows:
            did = str(row["domain_id"])
            if did in counts:
                counts[did] += int(row["cnt"])

    for did in domain_ids:
        drafts_root = data_dir / "domains" / did / "drafts"
        if not drafts_root.is_dir():
            continue
        for entry in drafts_root.iterdir():
            dfile = entry / "draft.json"
            if not (entry.is_dir() and dfile.is_file()):
                continue
            try:
                raw = json.loads(dfile.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if isinstance(raw, dict) and raw.get("status") in _PENDING_DRAFT_STATUSES:
                counts[did] += 1

    return counts


@router.get("/context")
def get_context(
    settings: WorkbenchSettings = Depends(get_settings),
    actor: ActorContext = Depends(get_actor_context),
) -> dict[str, Any]:
    domains = list_domains(settings.data_dir)
    domain_ids = [d["id"] for d in domains]
    pending_counts = _count_pending_releases_by_domain(settings.data_dir, domain_ids)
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
                "pending_release_count": pending_counts.get(did, 0),
                "suggested_questions": d.get("suggested_questions") or [],
                "module_suggested_questions": (
                    d.get("module_suggested_questions")
                    if isinstance(d.get("module_suggested_questions"), dict)
                    else {}
                ),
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


@router.get("/panorama/coverage")
def get_panorama_coverage(
    settings: WorkbenchSettings = Depends(get_settings),
) -> dict[str, Any]:
    """Return canonical Ontology Atlas V1.0 (M1–M8) mounted/unbuilt coverage across domains."""
    return load_panorama_coverage(settings.data_dir)


@router.get("/domains/{domain_id}/bundle")
def get_domain_bundle(
    domain_id: str,
    version: str | None = Query(default=None),
    settings: WorkbenchSettings = Depends(get_settings),
) -> dict[str, Any]:
    meta = ensure_domain_exists(settings.data_dir, domain_id)
    try:
        bundle = read_release_bundle(settings.data_dir, domain_id, version)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    spec = read_stage_mapping(settings.data_dir, domain_id)
    stage_mapping = resolve_term_stages(bundle, spec)
    stage_counts = {
        st: len(codes) for st, codes in stage_mapping.get("by_stage", {}).items()
    }
    atlas_assignments, atlas_primary, atlas_counts = classify_domain_release_modules(
        settings.data_dir, domain_id, bundle
    )
    module_maturity, cross_module_edge_count = compute_domain_module_maturity(
        settings.data_dir, domain_id, bundle
    )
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
        "atlas_module_assignments": atlas_assignments,
        "atlas_primary_module": atlas_primary,
        "atlas_module_counts": atlas_counts,
        "module_maturity": module_maturity,
        "cross_module_edge_count": cross_module_edge_count,
        "manifest": manifest,
    }


@router.get("/domains/{domain_id}/domain-rules")
def get_domain_rules(
    domain_id: str,
    version: str | None = Query(default=None),
    settings: WorkbenchSettings = Depends(get_settings),
) -> dict[str, Any]:
    ensure_domain_exists(settings.data_dir, domain_id)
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
    meta = ensure_domain_exists(settings.data_dir, domain_id)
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
    ensure_domain_exists(settings.data_dir, domain_id)
    try:
        payload = read_release_ontology_json(settings.data_dir, domain_id, version)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return JSONResponse(
        content=payload,
        headers=attachment_headers(f"{domain_id}-{version}-ontology.json", download),
    )


@router.get("/domains/{domain_id}/releases/{version}/atlas.html")
def get_release_atlas_html(
    domain_id: str,
    version: str,
    download: bool = Query(default=False),
    settings: WorkbenchSettings = Depends(get_settings),
) -> Response:
    ensure_domain_exists(settings.data_dir, domain_id)
    html_text = read_release_atlas_html(settings.data_dir, domain_id, version)
    if html_text is None:
        try:
            bundle = read_release_bundle(settings.data_dir, domain_id, version)
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        html_text = compile_offline_atlas_html(
            bundle, echarts_js_path=settings.echarts_bundle_path
        )
    return HTMLResponse(
        content=html_text,
        headers=attachment_headers(f"{domain_id}-{version}-atlas.html", download),
    )


@router.get("/domains/{domain_id}/drafts/{draft_id}/atlas.html")
def get_draft_atlas_html(
    domain_id: str,
    draft_id: str,
    download: bool = Query(default=False),
    settings: WorkbenchSettings = Depends(get_settings),
) -> Response:
    ensure_domain_exists(settings.data_dir, domain_id)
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
    return HTMLResponse(
        content=html_text,
        headers=attachment_headers(f"{domain_id}-{draft_id}-atlas.html", download),
    )


@router.get("/domains/{domain_id}/export-html")
def export_domain_html(
    domain_id: str,
    version: str | None = Query(default=None),
    draft_id: str | None = Query(default=None),
    download: bool = Query(default=True),
    settings: WorkbenchSettings = Depends(get_settings),
) -> Response:
    meta = ensure_domain_exists(settings.data_dir, domain_id)
    if draft_id:
        return get_draft_atlas_html(domain_id, draft_id, download=download, settings=settings)
    target_version = version or str(meta.get("head_version") or "")
    return get_release_atlas_html(domain_id, target_version, download=download, settings=settings)


@router.get("/domains/{domain_id}/stage-mapping")
def get_domain_stage_mapping(
    domain_id: str,
    version: str | None = Query(default=None),
    settings: WorkbenchSettings = Depends(get_settings),
) -> dict[str, Any]:
    ensure_domain_exists(settings.data_dir, domain_id)
    bundle = read_release_bundle(settings.data_dir, domain_id, version)
    spec = read_stage_mapping(settings.data_dir, domain_id)
    return {
        "spec": spec.model_dump(mode="json"),
        "resolved": resolve_term_stages(bundle, spec),
    }


@router.get("/domains/{domain_id}/git-history")
def get_domain_git_history(
    domain_id: str,
    settings: WorkbenchSettings = Depends(get_settings),
) -> dict[str, Any]:
    ensure_domain_exists(settings.data_dir, domain_id)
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
    ensure_domain_exists(settings.data_dir, domain_id)
    bundle = read_release_bundle(settings.data_dir, domain_id, version)
    rules = read_release_rules(settings.data_dir, domain_id, bundle.version)
    prompt = assemble_extraction_prompt(bundle, rules)
    return {
        "domain_id": domain_id,
        "version": bundle.version,
        "prompt": prompt,
    }
