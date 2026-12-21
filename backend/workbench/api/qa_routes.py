"""Decoupled TBox search, multi-hop path explorer, session CRUD, and FreeHand SSE Agent routes."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from workbench.actor import (
    ActorContext,
    ensure_owner_or_admin,
    get_actor_context,
    require_admin,
)
from workbench.api.common import SSE_RESPONSE_HEADERS, ensure_domain_exists
from workbench.config import WorkbenchSettings, get_settings
from workbench.governance.maturity_gaps import resolve_term_stages
from workbench.governance.store import (
    get_sqlite_path,
    read_release_bundle,
    read_stage_mapping,
)
from workbench.meta_schema.atlas_v1 import (
    module_label,
    require_valid_module_id,
    validate_module_id,
)
from workbench.plugin_host.bundle_importer import import_draft_from_path
from workbench.qa_engine.freehand_adapter import stream_freehand_agent_chat
from workbench.qa_engine.graph_explorer import find_relation_paths, search_tbox
from workbench.qa_engine.llm_config import (
    get_public_agent_config,
    resolve_runtime_llm,
    save_workbench_llm_config,
)
from workbench.qa_engine.qa_cancel_registry import request_cancel_qa_session
from workbench.qa_engine.sandbox import detect_sandbox_status
from workbench.qa_engine.sessions import (
    QaSessionBusyError,
    ScopeLockedError,
    acquire_qa_session_turn_lock,
    create_session,
    delete_session,
    get_session,
    get_session_dir,
    list_sessions,
    lock_session_scope,
    release_qa_session_turn_lock,
    update_session_scopes,
    update_session_web_search,
    validate_session_id,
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


class ScopeInput(BaseModel):
    domain_id: str
    version: str | None = None
    module_id: str = ""


class AgentChatRequest(BaseModel):
    messages: list[AgentMessageInput]
    version: str | None = None
    module_id: str | None = None
    session_id: str | None = None
    web_search_enabled: bool | None = None
    force_offline: bool = False


class MultiDomainAgentChatRequest(BaseModel):
    messages: list[AgentMessageInput]
    session_id: str | None = None
    scopes: list[ScopeInput] | None = None
    web_search_enabled: bool | None = None
    force_offline: bool = False


class SessionCreateRequest(BaseModel):
    domain_id: str | None = None
    version: str | None = None
    scopes: list[ScopeInput] | None = None
    title: str | None = None
    web_search_enabled: bool = True
    module_id: str | None = None


class SessionPatchRequest(BaseModel):
    scopes: list[ScopeInput] | None = None
    title: str | None = None
    web_search_enabled: bool | None = None
    module_id: str | None = None


class SessionImportDraftRequest(BaseModel):
    domain_id: str
    filename: str
    import_mode: str | None = None
    draft_id: str | None = None
    title: str | None = None


def _resolve_and_validate_scopes(
    data_dir: Path,
    raw_scopes: list[ScopeInput],
    *,
    require_module_id: bool = True,
    fallback_module_id: str | None = None,
) -> list[dict[str, str]]:
    """Validate every requested (domain_id, version, module_id) against registered releases and M1–M8."""
    if not raw_scopes:
        raise HTTPException(status_code=400, detail="请至少选择一个本体图谱")
    resolved: list[dict[str, str]] = []
    seen: set[tuple[str, str, str]] = set()
    for item in raw_scopes:
        did = (item.domain_id or "").strip()
        if not did:
            raise HTTPException(status_code=400, detail="domain_id 不能为空")
        raw_mid = (item.module_id or "").strip() or (fallback_module_id or "").strip()
        try:
            mid = require_valid_module_id(raw_mid) if require_module_id else validate_module_id(raw_mid)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        ensure_domain_exists(data_dir, did)
        ver_arg = (item.version or "").strip() or None
        try:
            bundle = read_release_bundle(data_dir, did, ver_arg)
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        key = (bundle.domain_id, bundle.version, mid)
        if key in seen:
            continue
        seen.add(key)
        entry: dict[str, str] = {
            "domain_id": bundle.domain_id,
            "version": bundle.version,
            "display_name": bundle.domain_name or bundle.domain_id,
        }
        if mid:
            entry["module_id"] = mid
        resolved.append(entry)
    if not resolved:
        raise HTTPException(status_code=400, detail="请至少选择一个本体图谱")
    if require_module_id and len(resolved) != 1:
        raise HTTPException(
            status_code=422,
            detail="新建问答会话必须锁定单一（材料/领域 × M1–M8 模块）坐标，不支持跨材料混选。",
        )
    return resolved


def _strip_scope_display_names(resolved: list[dict[str, str]]) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    for s in resolved:
        item: dict[str, str] = {"domain_id": s["domain_id"], "version": s["version"]}
        if s.get("module_id"):
            item["module_id"] = s["module_id"]
        out.append(item)
    return out


def _build_default_session_title(resolved: list[dict[str, str]]) -> str:
    if len(resolved) == 1 and resolved[0].get("module_id"):
        s0 = resolved[0]
        dname = s0.get("display_name") or s0["domain_id"]
        mid = s0["module_id"]
        return f"{dname} · {mid} {module_label(mid)}"
    names = [s.get("display_name") or s["domain_id"] for s in resolved]
    if not names:
        return "新对话"
    if len(names) == 1:
        return f"{names[0]} 新对话"
    if len(names) <= 3:
        return f"{' + '.join(names)} 新对话"
    return f"{names[0]} + {names[1]} 等 {len(names)} 个图谱 新对话"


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
    _admin: ActorContext = Depends(require_admin),
    settings: WorkbenchSettings = Depends(get_settings),
) -> dict[str, Any]:
    cfg = save_workbench_llm_config(settings.data_dir, body.model_dump())
    cfg["sandbox"] = detect_sandbox_status().to_dict()
    return cfg


@router.get("/agent/sessions")
def get_agent_sessions(
    domain_id: str | None = Query(default=None),
    include_all: bool = Query(default=False, alias="all"),
    actor: ActorContext = Depends(get_actor_context),
    settings: WorkbenchSettings = Depends(get_settings),
) -> dict[str, Any]:
    owner_keys: set[str] | None = None
    if settings.auth_enabled and not (include_all and actor.is_admin):
        owner_keys = {actor.owner_key} if actor.owner_key else set()
    return {
        "sessions": list_sessions(
            settings.data_dir, domain_id=domain_id, owner_keys=owner_keys
        )
    }


@router.post("/agent/sessions", status_code=201)
def post_agent_session(
    body: SessionCreateRequest,
    actor: ActorContext = Depends(get_actor_context),
    settings: WorkbenchSettings = Depends(get_settings),
) -> dict[str, Any]:
    if body.scopes is not None:
        raw_scopes = body.scopes
    elif body.domain_id:
        raw_scopes = [
            ScopeInput(
                domain_id=body.domain_id,
                version=body.version,
                module_id=body.module_id or "",
            )
        ]
    else:
        raise HTTPException(status_code=400, detail="请至少提供一个图谱范围（scopes 或 domain_id）")

    resolved = _resolve_and_validate_scopes(
        settings.data_dir,
        raw_scopes,
        require_module_id=True,
        fallback_module_id=body.module_id,
    )
    persisted_scopes = _strip_scope_display_names(resolved)
    custom_title = (body.title or "").strip()
    created = create_session(
        settings.data_dir,
        scopes=persisted_scopes,
        title=custom_title or _build_default_session_title(resolved),
        is_default_title=not bool(custom_title),
        web_search_enabled=body.web_search_enabled,
        module_id=persisted_scopes[0].get("module_id") or body.module_id,
        created_by=actor.owner_key,
        created_by_name=actor.name,
    )
    return {"session": created}


@router.get("/agent/sessions/{session_id}")
def get_agent_session_detail(
    session_id: str,
    actor: ActorContext = Depends(get_actor_context),
    settings: WorkbenchSettings = Depends(get_settings),
) -> dict[str, Any]:
    try:
        sess = get_session(settings.data_dir, session_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    ensure_owner_or_admin(sess.get("created_by"), actor, settings, resource_label="QA 对话")
    return {"session": sess}


@router.patch("/agent/sessions/{session_id}")
def patch_agent_session(
    session_id: str,
    body: SessionPatchRequest,
    actor: ActorContext = Depends(get_actor_context),
    settings: WorkbenchSettings = Depends(get_settings),
) -> dict[str, Any]:
    try:
        existing = get_session(settings.data_dir, session_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    ensure_owner_or_admin(existing.get("created_by"), actor, settings, resource_label="QA 对话")

    if body.scopes is None:
        if body.module_id is not None:
            if existing.get("scope_locked") or int(existing.get("message_count") or 0) > 0:
                raise HTTPException(
                    status_code=409,
                    detail="该会话已锁定图谱范围与模块，发送首问后不可修改；请新建对话切换模块。",
                )
            try:
                strict_mid = require_valid_module_id(body.module_id)
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
            return {
                "session": update_session_scopes(
                    settings.data_dir,
                    session_id,
                    scopes=existing.get("scopes") or [],
                    module_id=strict_mid,
                    web_search_enabled=body.web_search_enabled,
                )
            }
        if body.web_search_enabled is not None:
            existing = update_session_web_search(
                settings.data_dir, session_id, web_search_enabled=body.web_search_enabled
            )
        return {"session": existing}

    if existing.get("scope_locked") or int(existing.get("message_count") or 0) > 0:
        raise HTTPException(
            status_code=409,
            detail="该会话已锁定图谱范围，发送首问后不可修改；请新建对话切换图谱。",
        )

    resolved = _resolve_and_validate_scopes(
        settings.data_dir,
        body.scopes,
        require_module_id=True,
        fallback_module_id=body.module_id,
    )
    persisted_scopes = _strip_scope_display_names(resolved)
    try:
        updated = update_session_scopes(
            settings.data_dir,
            session_id,
            scopes=persisted_scopes,
            default_title=_build_default_session_title(resolved),
            title=body.title,
            web_search_enabled=body.web_search_enabled,
            module_id=body.module_id,
        )
    except ScopeLockedError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"session": updated}


@router.delete("/agent/sessions/{session_id}")
def delete_agent_session(
    session_id: str,
    actor: ActorContext = Depends(get_actor_context),
    settings: WorkbenchSettings = Depends(get_settings),
) -> dict[str, Any]:
    try:
        if settings.auth_enabled:
            try:
                existing = get_session(settings.data_dir, session_id)
                ensure_owner_or_admin(
                    existing.get("created_by"), actor, settings, resource_label="QA 对话"
                )
            except FileNotFoundError:
                pass
        delete_session(settings.data_dir, session_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"deleted": True, "session_id": session_id}


@router.post("/agent/sessions/{session_id}/cancel")
def post_cancel_agent_session(
    session_id: str,
    actor: ActorContext = Depends(get_actor_context),
    settings: WorkbenchSettings = Depends(get_settings),
) -> dict[str, Any]:
    try:
        sid = validate_session_id(session_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if settings.auth_enabled:
        try:
            existing = get_session(settings.data_dir, sid)
            ensure_owner_or_admin(
                existing.get("created_by"), actor, settings, resource_label="QA 对话"
            )
        except FileNotFoundError:
            pass
    cancelled = request_cancel_qa_session(settings.data_dir, sid)
    return {"cancelled": cancelled, "session_id": sid}


@router.post("/agent/sessions/{session_id}/import-draft", status_code=201)
def post_import_session_draft(
    session_id: str,
    body: SessionImportDraftRequest,
    settings: WorkbenchSettings = Depends(get_settings),
    actor: ActorContext = Depends(get_actor_context),
) -> dict[str, Any]:
    ensure_domain_exists(settings.data_dir, body.domain_id)
    if settings.auth_enabled:
        try:
            sess = get_session(settings.data_dir, session_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        ensure_owner_or_admin(sess.get("created_by"), actor, settings, resource_label="QA 对话")
    try:
        sdir = get_session_dir(settings.data_dir, session_id).resolve()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    target = (sdir / body.filename).resolve()
    if (
        target.parent != sdir
        or not target.is_file()
        or target.name in {"meta.json", "transcript.json", "config.json", "citations.json"}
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


def _prepare_chat_session_and_scopes(
    data_dir: Path,
    *,
    session_id: str | None,
    requested_scopes: list[ScopeInput] | None,
    requested_web_search: bool | None = None,
    actor: ActorContext | None = None,
    settings: WorkbenchSettings | None = None,
) -> tuple[str, list[dict[str, str]], bool]:
    """Resolve session + enforce session-level scope locking (HTTP 409 on conflict)."""
    existing: dict[str, Any] | None = None
    if session_id:
        try:
            existing = get_session(data_dir, session_id)
        except FileNotFoundError:
            existing = None
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    if existing is not None:
        if actor is not None and settings is not None:
            ensure_owner_or_admin(
                existing.get("created_by"), actor, settings, resource_label="QA 对话"
            )
        eff_ws = (
            bool(requested_web_search)
            if requested_web_search is not None
            else bool(existing.get("web_search_enabled", True))
        )
        if requested_web_search is not None:
            update_session_web_search(
                data_dir, existing["session_id"], web_search_enabled=eff_ws
            )
        if existing.get("scope_locked") or int(existing.get("message_count") or 0) > 0:
            if requested_scopes is not None:
                req_resolved = _resolve_and_validate_scopes(
                    data_dir, requested_scopes, require_module_id=False
                )
                try:
                    lock_session_scope(
                        data_dir,
                        existing["session_id"],
                        scopes=_strip_scope_display_names(req_resolved),
                    )
                except ScopeLockedError as exc:
                    raise HTTPException(status_code=409, detail=str(exc)) from exc
            locked_inputs = [
                ScopeInput(
                    domain_id=s["domain_id"],
                    version=s.get("version") or None,
                    module_id=str(s.get("module_id") or existing.get("module_id") or ""),
                )
                for s in (existing.get("scopes") or [])
            ]
            resolved = _resolve_and_validate_scopes(
                data_dir, locked_inputs, require_module_id=False
            )
            return str(existing["session_id"]), resolved, eff_ws

        # Existing unlocked session: apply requested scopes (if any) and lock immediately
        if requested_scopes is not None:
            resolved = _resolve_and_validate_scopes(
                data_dir, requested_scopes, require_module_id=True
            )
        else:
            existing_inputs = [
                ScopeInput(
                    domain_id=s["domain_id"],
                    version=s.get("version") or None,
                    module_id=str(s.get("module_id") or existing.get("module_id") or ""),
                )
                for s in (existing.get("scopes") or [])
            ]
            resolved = _resolve_and_validate_scopes(
                data_dir, existing_inputs, require_module_id=True
            )
        try:
            lock_session_scope(
                data_dir,
                existing["session_id"],
                scopes=_strip_scope_display_names(resolved),
                default_title=_build_default_session_title(resolved),
            )
        except ScopeLockedError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return str(existing["session_id"]), resolved, eff_ws

    # No existing session on disk: require explicit scopes + valid M1–M8 module_id, create & lock
    if not requested_scopes:
        raise HTTPException(status_code=400, detail="请至少选择一个本体图谱")
    resolved = _resolve_and_validate_scopes(
        data_dir, requested_scopes, require_module_id=True
    )
    persisted = _strip_scope_display_names(resolved)
    eff_ws = True if requested_web_search is None else bool(requested_web_search)
    try:
        created = create_session(
            data_dir,
            scopes=persisted,
            title=_build_default_session_title(resolved),
            session_id=session_id,
            is_default_title=True,
            web_search_enabled=eff_ws,
            created_by=actor.owner_key if actor else "",
            created_by_name=actor.name if actor else "",
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    sid = str(created["session_id"])
    lock_session_scope(data_dir, sid, scopes=persisted)
    return sid, resolved, eff_ws


def _build_chat_streaming_response(
    *,
    settings: WorkbenchSettings,
    session_id: str,
    resolved_scopes: list[dict[str, str]],
    messages: list[AgentMessageInput],
    web_search_enabled: bool,
    force_offline: bool,
) -> StreamingResponse:
    try:
        turn_id = acquire_qa_session_turn_lock(settings.data_dir, session_id)
    except QaSessionBusyError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    runtime_llm = resolve_runtime_llm(settings.data_dir, force_offline=force_offline)
    msg_dicts = [{"role": m.role, "content": m.content} for m in messages]
    primary = resolved_scopes[0]

    def _guarded_stream():
        try:
            yield from stream_freehand_agent_chat(
                data_dir=settings.data_dir,
                repo_root=settings.repo_root,
                corpus_dir=settings.corpus_dir,
                domain_id=primary["domain_id"],
                domain_name=primary["display_name"],
                version=primary["version"],
                scopes=resolved_scopes,
                messages=msg_dicts,
                runtime_llm=runtime_llm,
                session_id=session_id,
                web_search_enabled=web_search_enabled,
            )
        finally:
            release_qa_session_turn_lock(settings.data_dir, session_id, turn_id)

    return StreamingResponse(
        _guarded_stream(),
        media_type="text/event-stream",
        headers=SSE_RESPONSE_HEADERS,
    )


@router.post("/agent/chat")
def post_multi_domain_agent_chat(
    body: MultiDomainAgentChatRequest,
    actor: ActorContext = Depends(get_actor_context),
    settings: WorkbenchSettings = Depends(get_settings),
) -> StreamingResponse:
    sid, resolved_scopes, eff_ws = _prepare_chat_session_and_scopes(
        settings.data_dir,
        session_id=body.session_id,
        requested_scopes=body.scopes,
        requested_web_search=body.web_search_enabled,
        actor=actor,
        settings=settings,
    )
    return _build_chat_streaming_response(
        settings=settings,
        session_id=sid,
        resolved_scopes=resolved_scopes,
        messages=body.messages,
        web_search_enabled=eff_ws,
        force_offline=body.force_offline,
    )


@router.post("/domains/{domain_id}/agent/chat")
def post_domain_agent_chat(
    domain_id: str,
    body: AgentChatRequest,
    actor: ActorContext = Depends(get_actor_context),
    settings: WorkbenchSettings = Depends(get_settings),
) -> StreamingResponse:
    if body.module_id is not None:
        eff_module_id = body.module_id
    else:
        eff_module_id = ""
        if body.session_id:
            try:
                existing = get_session(settings.data_dir, body.session_id)
            except (FileNotFoundError, ValueError):
                existing = None
            if existing is not None:
                for sc in existing.get("scopes") or []:
                    if isinstance(sc, dict) and str(sc.get("domain_id") or "") == domain_id:
                        cand_mid = str(sc.get("module_id") or "").strip()
                        if cand_mid:
                            eff_module_id = cand_mid
                            break
                if not eff_module_id and str(existing.get("domain_id") or "") == domain_id:
                    eff_module_id = str(existing.get("module_id") or "").strip()

    sid, resolved_scopes, eff_ws = _prepare_chat_session_and_scopes(
        settings.data_dir,
        session_id=body.session_id,
        requested_scopes=[
            ScopeInput(
                domain_id=domain_id,
                version=body.version,
                module_id=eff_module_id,
            )
        ],
        requested_web_search=body.web_search_enabled,
        actor=actor,
        settings=settings,
    )
    return _build_chat_streaming_response(
        settings=settings,
        session_id=sid,
        resolved_scopes=resolved_scopes,
        messages=body.messages,
        web_search_enabled=eff_ws,
        force_offline=body.force_offline,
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
