"""Decoupled TBox search, multi-hop path explorer, session CRUD, and FreeHand SSE Agent routes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from workbench.actor import ActorContext, get_actor_context
from workbench.api.common import ensure_domain_exists
from workbench.config import WorkbenchSettings, get_settings
from workbench.governance.maturity_gaps import resolve_term_stages
from workbench.governance.store import (
    get_sqlite_path,
    read_release_bundle,
    read_stage_mapping,
)
from workbench.plugin_host.bundle_importer import import_draft_from_path
from workbench.qa_engine.freehand_adapter import stream_freehand_agent_chat
from workbench.qa_engine.graph_explorer import find_relation_paths, search_tbox
from workbench.qa_engine.llm_config import (
    get_public_agent_config,
    resolve_runtime_llm,
    save_workbench_llm_config,
)
from workbench.qa_engine.sandbox import detect_sandbox_status
from workbench.qa_engine.sessions import (
    create_session,
    delete_session,
    get_session,
    get_session_dir,
    list_sessions,
)
from workbench.qa_engine.tbox_qa import answer_tbox_question

router = APIRouter()


class QaRequest(BaseModel):
    question: str
    version: str | None = None


class AgentConfigUpdateRequest(BaseModel):
    mode: str = Field(default="auto")
    provider_id: str | None = None
    model: str | None = None
    base_url: str | None = None
    api_key: str | None = None


class AgentMessageInput(BaseModel):
    role: str
    content: str


class AgentChatRequest(BaseModel):
    messages: list[AgentMessageInput]
    version: str | None = None
    session_id: str | None = None
    force_offline: bool = False


class SessionCreateRequest(BaseModel):
    domain_id: str
    version: str | None = None
    title: str | None = None


class SessionImportDraftRequest(BaseModel):
    domain_id: str
    filename: str
    import_mode: str | None = None
    draft_id: str | None = None
    title: str | None = None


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


@router.get("/agent/config")
def get_agent_config(
    settings: WorkbenchSettings = Depends(get_settings),
) -> dict[str, Any]:
    cfg = get_public_agent_config(settings.data_dir)
    cfg["sandbox"] = detect_sandbox_status().to_dict()
    return cfg


@router.put("/agent/config")
def put_agent_config(
    body: AgentConfigUpdateRequest,
    settings: WorkbenchSettings = Depends(get_settings),
) -> dict[str, Any]:
    cfg = save_workbench_llm_config(settings.data_dir, body.model_dump())
    cfg["sandbox"] = detect_sandbox_status().to_dict()
    return cfg


@router.get("/agent/sessions")
def get_agent_sessions(
    domain_id: str | None = Query(default=None),
    settings: WorkbenchSettings = Depends(get_settings),
) -> dict[str, Any]:
    return {"sessions": list_sessions(settings.data_dir, domain_id=domain_id)}


@router.post("/agent/sessions", status_code=201)
def post_agent_session(
    body: SessionCreateRequest,
    settings: WorkbenchSettings = Depends(get_settings),
) -> dict[str, Any]:
    ensure_domain_exists(settings.data_dir, body.domain_id)
    bundle = read_release_bundle(settings.data_dir, body.domain_id, body.version)
    created = create_session(
        settings.data_dir,
        domain_id=body.domain_id,
        version=bundle.version,
        title=body.title,
    )
    return {"session": created}


@router.get("/agent/sessions/{session_id}")
def get_agent_session_detail(
    session_id: str,
    settings: WorkbenchSettings = Depends(get_settings),
) -> dict[str, Any]:
    try:
        return {"session": get_session(settings.data_dir, session_id)}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.delete("/agent/sessions/{session_id}")
def delete_agent_session(
    session_id: str,
    settings: WorkbenchSettings = Depends(get_settings),
) -> dict[str, Any]:
    try:
        delete_session(settings.data_dir, session_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"deleted": True, "session_id": session_id}


@router.post("/agent/sessions/{session_id}/import-draft", status_code=201)
def post_import_session_draft(
    session_id: str,
    body: SessionImportDraftRequest,
    settings: WorkbenchSettings = Depends(get_settings),
    actor: ActorContext = Depends(get_actor_context),
) -> dict[str, Any]:
    ensure_domain_exists(settings.data_dir, body.domain_id)
    try:
        sdir = get_session_dir(settings.data_dir, session_id).resolve()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    target = (sdir / body.filename).resolve()
    if (
        target.parent != sdir
        or not target.is_file()
        or target.name in {"meta.json", "transcript.json", "config.json"}
        or target.name.startswith(".")
    ):
        raise HTTPException(status_code=404, detail=f"Session draft file not found: {body.filename}")
    mode = body.import_mode if body.import_mode in {"subgraph_upsert", "full_snapshot"} else "subgraph_upsert"
    res = import_draft_from_path(
        data_dir=settings.data_dir,
        domain_id=body.domain_id,
        source_path=target,
        actor=actor,
        import_mode=mode,  # type: ignore[arg-type]
        draft_id=body.draft_id,
        title=body.title,
    )
    return res.model_dump(mode="json")


@router.post("/domains/{domain_id}/agent/chat")
def post_domain_agent_chat(
    domain_id: str,
    body: AgentChatRequest,
    settings: WorkbenchSettings = Depends(get_settings),
) -> StreamingResponse:
    ensure_domain_exists(settings.data_dir, domain_id)
    bundle = read_release_bundle(settings.data_dir, domain_id, body.version)
    runtime_llm = resolve_runtime_llm(
        settings.data_dir, force_offline=body.force_offline
    )
    messages = [{"role": m.role, "content": m.content} for m in body.messages]
    return StreamingResponse(
        stream_freehand_agent_chat(
            data_dir=settings.data_dir,
            repo_root=settings.repo_root,
            domain_id=bundle.domain_id,
            domain_name=bundle.domain_name,
            version=bundle.version,
            messages=messages,
            runtime_llm=runtime_llm,
            session_id=body.session_id,
        ),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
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
    ensure_domain_exists(settings.data_dir, domain_id)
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
    ensure_domain_exists(settings.data_dir, domain_id)
    bundle = read_release_bundle(settings.data_dir, domain_id, version)
    spec = read_stage_mapping(settings.data_dir, domain_id)
    stage_assignments = resolve_term_stages(bundle, spec).get("term_stages", {})
    stage_arg = target_stage_or_kind or target_stage
    raw_paths = find_relation_paths(
        bundle=bundle,
        start_code=start_code,
        target_code=target_code,
        target_stage_or_kind=stage_arg,
        max_hops=max_hops,
        stage_assignments=stage_assignments,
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
    ensure_domain_exists(settings.data_dir, domain_id)
    bundle = read_release_bundle(settings.data_dir, domain_id, body.version)
    spec = read_stage_mapping(settings.data_dir, domain_id)
    stage_assignments = resolve_term_stages(bundle, spec).get("term_stages", {})
    sqlite_path = get_sqlite_path(settings.data_dir)
    llm_config = {
        "llm_base_url": settings.llm_base_url,
        "llm_api_key": settings.llm_api_key,
        "llm_model": settings.llm_model,
    }
    return answer_tbox_question(
        sqlite_path,
        bundle,
        body.question,
        llm_config=llm_config,
        stage_assignments=stage_assignments,
    )
