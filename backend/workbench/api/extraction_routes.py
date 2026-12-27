"""FastAPI routes for 4-source academic search, single-instance online extraction jobs, and multi-turn ontology-building sessions."""

from __future__ import annotations

import json
import os
import queue
import threading
from typing import Any, Iterator
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import StreamingResponse

from workbench.actor import (
    ActorContext,
    ensure_owner_or_admin,
    ensure_session_owner,
    get_actor_context,
)
from workbench.api.common import (
    SSE_RESPONSE_HEADERS,
    parse_literature_multipart_upload,
    translate_literature_upload_error,
    validate_optional_domain_id,
)
from workbench.api.extraction_schemas import (
    AcademicSearchRequest,
    ExtractionJobCreateRequest,
    ExtractionSessionCreateRequest,
    ExtractionSessionMessageRequest,
    ExtractionSessionPatchRequest,
    ExtractionSessionSubmitRequest,
)
from workbench.auth_migration import claim_legacy_unowned_sessions
from workbench.config import WorkbenchSettings, get_settings
from workbench.extraction.academic_search import parallel_academic_search
from workbench.extraction.attachment_parser import MAX_AGENT_ATTACHMENT_BYTES
from workbench.extraction.job_manager import (
    ExtractionLockConflictError,
    extraction_job_manager,
)
from workbench.extraction.literature_service import (
    LiteratureUploadTooLargeError,
    LiteratureUploadValidationError,
)
from workbench.extraction.session_refinement_helpers import (
    force_stop_stale_session_record,
)
from workbench.extraction.session_service import (
    ExtractionSessionStateError,
    ExtractionTargetLockedError,
    create_ontology_build_session,
    delete_ontology_build_session,
    patch_ontology_build_session,
    process_session_message,
    submit_session_draft,
    upload_session_literature,
)
from workbench.extraction.session_store import (
    get_extraction_session_record,
    list_extraction_session_records,
)
from workbench.governance.release_service import GateBlockedError
from workbench.governance.store import read_literature_manifest
from workbench.qa_engine.llm_config import resolve_whitelisted_model_override

router = APIRouter()


def _is_offline_env() -> bool:
    return (os.environ.get("ONTOLOGY_LLM_OFFLINE") or "").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }


def _raise_lock_conflict_http(exc: ExtractionLockConflictError) -> HTTPException:
    owner = str(exc.running_job.get("proposed_by") or "").strip()
    msg = (
        f"当前 {owner} 正在执行在线抽取任务（{exc.running_job.get('domain_name') or exc.running_job.get('domain_id') or '进行中'}），请等待其完成后再启动新任务。"
        if owner
        else str(exc)
    )
    return HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail={
            "code": "extraction_lock_busy",
            "message": msg,
            "running_job": {
                "job_id": exc.running_job.get("job_id"),
                "session_id": exc.running_job.get("session_id"),
                "domain_id": exc.running_job.get("domain_id"),
                "domain_name": exc.running_job.get("domain_name"),
                "mode": exc.running_job.get("mode"),
                "topic": exc.running_job.get("topic"),
                "stage": exc.running_job.get("stage"),
                "stage_label": exc.running_job.get("stage_label"),
                "proposed_by": owner,
                "started_at": exc.running_job.get("started_at"),
            },
        },
    )


@router.post("/extraction/search-papers")
def post_extraction_search_papers(
    body: AcademicSearchRequest,
    settings: WorkbenchSettings = Depends(get_settings),
) -> dict[str, Any]:
    """Parallel 4-source open academic search (OpenAlex + Europe PMC + Crossref + arXiv) deduplicated by DOI."""
    did = validate_optional_domain_id(body.domain_id)
    manifest = read_literature_manifest(settings.data_dir, did) if did else None

    try:
        return parallel_academic_search(
            body.query,
            limit=body.limit,
            manifest=manifest,
            stub_mode=bool(body.stub_mode or _is_offline_env()),
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "invalid_search_query", "message": str(exc)},
        ) from exc


@router.post("/extraction/jobs", status_code=status.HTTP_201_CREATED)
def post_create_extraction_job(
    body: ExtractionJobCreateRequest,
    settings: WorkbenchSettings = Depends(get_settings),
    actor: ActorContext = Depends(get_actor_context),
) -> dict[str, Any]:
    """Start a single-instance online extraction job (`incremental` or `cold_start`), returning 409 if mutex lock is busy."""
    try:
        job = extraction_job_manager.start_job(
            data_dir=settings.data_dir,
            corpus_dir=settings.corpus_dir,
            repo_root=settings.repo_root,
            actor=actor,
            mode=body.mode,
            domain_id=body.domain_id,
            domain_name=body.domain_name,
            baseline_version=body.baseline_version,
            topic=body.topic,
            scope_boundary=body.scope_boundary,
            selected_source_ids=body.selected_source_ids,
            selected_search_candidates=body.selected_search_candidates,
            allow_auto_search=body.allow_auto_search,
            draft_label=body.draft_label,
            stub_mode=body.stub_mode,
            stub_delay_ms=body.stub_delay_ms,
        )
        return {**job, "job": job}
    except ExtractionLockConflictError as exc:
        raise _raise_lock_conflict_http(exc) from exc
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "domain_or_baseline_not_found", "message": str(exc)},
        ) from exc
    except (LiteratureUploadValidationError, ValueError) as exc:
        msg = str(exc)
        http_code = 400 if ("非法" in msg or "不能为空" in msg) else 422
        raise HTTPException(
            status_code=http_code,
            detail={"code": "invalid_extraction_request", "message": msg},
        ) from exc


@router.get("/extraction/jobs")
def get_extraction_jobs(
    domain_id: str | None = Query(default=None),
    include_all: bool = Query(default=False, alias="all"),
    limit: int = Query(default=25, ge=1, le=100),
    actor: ActorContext = Depends(get_actor_context),
    settings: WorkbenchSettings = Depends(get_settings),
) -> dict[str, Any]:
    """List recent online extraction jobs (owner-filtered when auth is enabled) and active mutex holder."""
    did = validate_optional_domain_id(domain_id)
    owner_filter: str | None = None
    if settings.auth_enabled and not (include_all and actor.is_admin):
        owner_filter = actor.owner_key

    jobs = extraction_job_manager.list_jobs(
        settings.data_dir, domain_id=did, limit=limit, owner_key=owner_filter
    )
    active = extraction_job_manager.get_active_job_summary(settings.data_dir)
    return {
        "active_job": active,
        "jobs": jobs,
    }


@router.get("/extraction/jobs/{job_id}")
def get_extraction_job_detail(
    job_id: str,
    actor: ActorContext = Depends(get_actor_context),
    settings: WorkbenchSettings = Depends(get_settings),
) -> dict[str, Any]:
    """Poll real-time status, stage progress, papers, review rounds, metrics, and resulting draft_id for a job."""
    try:
        job = extraction_job_manager.get_job(settings.data_dir, job_id)
        if settings.auth_enabled:
            ensure_owner_or_admin(
                job.get("owner_key") or job.get("proposed_by"),
                actor,
                settings,
                resource_label="抽取任务",
            )
        return {**job, "job": job}
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "invalid_job_id", "message": str(exc)},
        ) from exc
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=404,
            detail={"code": "job_not_found", "message": str(exc)},
        ) from exc


@router.post("/extraction/jobs/{job_id}/cancel")
def post_cancel_extraction_job(
    job_id: str,
    actor: ActorContext = Depends(get_actor_context),
    settings: WorkbenchSettings = Depends(get_settings),
) -> dict[str, Any]:
    """Cancel a running online extraction job and immediately release the global mutex lock."""
    try:
        if settings.auth_enabled:
            existing = extraction_job_manager.get_job(settings.data_dir, job_id)
            ensure_owner_or_admin(
                existing.get("owner_key") or existing.get("proposed_by"),
                actor,
                settings,
                resource_label="抽取任务",
            )
        job = extraction_job_manager.cancel_job(settings.data_dir, job_id)
        return {**job, "job": job}
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "invalid_job_id", "message": str(exc)},
        ) from exc
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=404,
            detail={"code": "job_not_found", "message": str(exc)},
        ) from exc


# ---------------------------------------------------------------------------
# Multi-Turn Conversational Ontology-Building Sessions (`/extraction/sessions`)
# ---------------------------------------------------------------------------


@router.get("/extraction/sessions")
def get_extraction_sessions(
    domain_id: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    actor: ActorContext = Depends(get_actor_context),
    settings: WorkbenchSettings = Depends(get_settings),
) -> dict[str, Any]:
    """List multi-turn ontology-building sessions strictly scoped to the current account when auth is enabled."""
    if settings.auth_enabled:
        claim_legacy_unowned_sessions(settings.data_dir)
    did = validate_optional_domain_id(domain_id)
    sessions = list_extraction_session_records(settings.data_dir, domain_id=did, limit=limit)
    if settings.auth_enabled:
        sessions = [
            s for s in sessions if str(s.get("created_by") or "").strip() == actor.owner_key
        ]
    active = extraction_job_manager.get_active_job_summary(settings.data_dir)
    return {
        "active_job": active,
        "sessions": sessions,
    }


@router.post("/extraction/sessions", status_code=status.HTTP_201_CREATED)
def post_create_extraction_session(
    body: ExtractionSessionCreateRequest,
    settings: WorkbenchSettings = Depends(get_settings),
    actor: ActorContext = Depends(get_actor_context),
) -> dict[str, Any]:
    """Create a new multi-turn ontology-building session (`incremental` or `cold_start`)."""
    try:
        sess = create_ontology_build_session(
            settings.data_dir,
            actor=actor,
            mode=body.mode,
            domain_id=body.domain_id,
            domain_name=body.domain_name,
            baseline_version=body.baseline_version,
            target_module_id=body.target_module_id,
            target_module_ids=body.target_module_ids,
            title=body.title,
        )
        return {"session": sess}
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=404,
            detail={"code": "domain_not_found", "message": str(exc)},
        ) from exc
    except (LiteratureUploadValidationError, ValueError) as exc:
        msg = str(exc)
        code_status = 422 if "模块" in msg else (400 if ("非法" in msg or "不支持" in msg) else 422)
        raise HTTPException(
            status_code=code_status,
            detail={"code": "invalid_session_target", "message": msg},
        ) from exc


@router.get("/extraction/sessions/{session_id}")
def get_extraction_session_detail(
    session_id: str,
    actor: ActorContext = Depends(get_actor_context),
    settings: WorkbenchSettings = Depends(get_settings),
) -> dict[str, Any]:
    """Fetch full multi-turn session detail including messages, candidate papers, materials, and private draft."""
    try:
        sess = get_extraction_session_record(settings.data_dir, session_id)
        ensure_session_owner(sess.get("created_by"), actor, settings, resource_label="建本体会话")
        return {"session": sess}
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "invalid_session_id", "message": str(exc)},
        ) from exc
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=404,
            detail={"code": "session_not_found", "message": str(exc)},
        ) from exc


@router.patch("/extraction/sessions/{session_id}")
def patch_extraction_session_route(
    session_id: str,
    body: ExtractionSessionPatchRequest,
    actor: ActorContext = Depends(get_actor_context),
    settings: WorkbenchSettings = Depends(get_settings),
) -> dict[str, Any]:
    """Update target before lock (409 after lock), title, checked candidate papers, or excluded term codes."""
    try:
        existing = get_extraction_session_record(settings.data_dir, session_id)
        ensure_session_owner(existing.get("created_by"), actor, settings, resource_label="建本体会话")
        updated = patch_ontology_build_session(
            settings.data_dir,
            session_id,
            mode=body.mode,
            domain_id=body.domain_id,
            domain_name=body.domain_name,
            baseline_version=body.baseline_version,
            target_module_id=body.target_module_id,
            target_module_ids=body.target_module_ids,
            title=body.title,
            pinned=body.pinned,
            selected_candidate_ids=body.selected_candidate_ids,
            excluded_codes=body.excluded_codes,
        )
        return {"session": updated}
    except ExtractionTargetLockedError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "target_locked", "message": str(exc)},
        ) from exc
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=404,
            detail={"code": "session_or_domain_not_found", "message": str(exc)},
        ) from exc
    except (LiteratureUploadValidationError, ValueError) as exc:
        msg = str(exc)
        code_status = 422 if "模块" in msg else (400 if "非法" in msg else 422)
        raise HTTPException(
            status_code=code_status,
            detail={"code": "invalid_session_patch", "message": msg},
        ) from exc


@router.delete("/extraction/sessions/{session_id}")
def delete_extraction_session_route(
    session_id: str,
    actor: ActorContext = Depends(get_actor_context),
    settings: WorkbenchSettings = Depends(get_settings),
) -> dict[str, Any]:
    """Delete a multi-turn ontology-building session and its isolated workspace."""
    try:
        existing = get_extraction_session_record(settings.data_dir, session_id)
        ensure_session_owner(existing.get("created_by"), actor, settings, resource_label="建本体会话")
        if existing.get("status") in ("searching", "extracting") or extraction_job_manager.is_session_turn_active(
            settings.data_dir, session_id
        ):
            extraction_job_manager.cancel_session_turn(settings.data_dir, session_id, wait_timeout=5.0)
            if not extraction_job_manager.is_session_turn_active(settings.data_dir, session_id):
                force_stop_stale_session_record(settings.data_dir, session_id)
        delete_ontology_build_session(settings.data_dir, session_id)
        return {"ok": True, "session_id": session_id}
    except ExtractionSessionStateError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "session_busy", "message": str(exc)},
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "invalid_session_id", "message": str(exc)},
        ) from exc
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=404,
            detail={"code": "session_not_found", "message": str(exc)},
        ) from exc


@router.post("/extraction/sessions/{session_id}/upload", status_code=status.HTTP_201_CREATED)
async def post_extraction_session_upload(
    session_id: str,
    request: Request,
    actor: ActorContext = Depends(get_actor_context),
    settings: WorkbenchSettings = Depends(get_settings),
) -> dict[str, Any]:
    """Upload a local PDF/JATS XML paper and attach it directly to the session's material box and candidates."""
    try:
        existing = get_extraction_session_record(settings.data_dir, session_id)
        ensure_session_owner(existing.get("created_by"), actor, settings, resource_label="建本体会话")
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=404,
            detail={"code": "session_not_found", "message": str(exc)},
        ) from exc
    parsed = await parse_literature_multipart_upload(request, max_bytes=MAX_AGENT_ATTACHMENT_BYTES)
    try:
        return upload_session_literature(
            data_dir=settings.data_dir,
            corpus_dir=settings.corpus_dir,
            session_id=session_id,
            filename=parsed.filename,
            content=parsed.content,
            doi=parsed.doi,
            title=parsed.title,
            code_number=parsed.code_number,
        )
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=404,
            detail={"code": "session_not_found", "message": str(exc)},
        ) from exc
    except (LiteratureUploadTooLargeError, LiteratureUploadValidationError, ValueError) as exc:
        raise translate_literature_upload_error(exc) from exc


@router.post("/extraction/sessions/{session_id}/messages")
def post_extraction_session_message(
    session_id: str,
    body: ExtractionSessionMessageRequest,
    settings: WorkbenchSettings = Depends(get_settings),
    actor: ActorContext = Depends(get_actor_context),
) -> dict[str, Any]:
    """Execute a conversational turn (paper search/selection, initial FreeHand build, or oral refinement) and return JSON."""
    try:
        existing = get_extraction_session_record(settings.data_dir, session_id)
        ensure_session_owner(existing.get("created_by"), actor, settings, resource_label="建本体会话")
        return process_session_message(
            data_dir=settings.data_dir,
            corpus_dir=settings.corpus_dir,
            repo_root=settings.repo_root,
            actor=actor,
            session_id=session_id,
            content=body.content,
            action=body.action,
            selected_candidate_ids=body.selected_candidate_ids,
            model_id=body.model_id,
            direct_bypass=body.direct_bypass,
            stub_mode=body.stub_mode,
            stub_delay_ms=body.stub_delay_ms,
        )
    except ExtractionLockConflictError as exc:
        raise _raise_lock_conflict_http(exc) from exc
    except ExtractionSessionStateError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "session_busy", "message": str(exc)},
        ) from exc
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=404,
            detail={"code": "session_or_domain_not_found", "message": str(exc)},
        ) from exc
    except (LiteratureUploadValidationError, ValueError) as exc:
        msg = str(exc)
        code_status = 400 if ("非法" in msg or "不能为空" in msg) else 422
        raise HTTPException(
            status_code=code_status,
            detail={"code": "invalid_message_request", "message": msg},
        ) from exc
    except RuntimeError as exc:
        raise HTTPException(
            status_code=500,
            detail={"code": "extraction_turn_failed", "message": str(exc)},
        ) from exc


@router.post("/extraction/sessions/{session_id}/messages/stream")
def stream_extraction_session_message(
    session_id: str,
    body: ExtractionSessionMessageRequest,
    settings: WorkbenchSettings = Depends(get_settings),
    actor: ActorContext = Depends(get_actor_context),
) -> StreamingResponse:
    """SSE streaming endpoint for conversational ontology-building turns (pushes stage, log, metrics, done/error)."""
    try:
        sess = get_extraction_session_record(settings.data_dir, session_id)
        ensure_session_owner(sess.get("created_by"), actor, settings, resource_label="建本体会话")
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "invalid_session_id", "message": str(exc)},
        ) from exc
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=404,
            detail={"code": "session_not_found", "message": str(exc)},
        ) from exc

    clean_text = (body.content or "").strip()
    if not clean_text and body.action == "start_extraction":
        clean_text = "确认选文并开始建本体"
    if not clean_text:
        raise HTTPException(
            status_code=400,
            detail={"code": "empty_message", "message": "发送的消息内容不能为空。"},
        )
    if sess.get("status") in ("searching", "extracting"):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "session_busy", "message": "当前会话正在处理上一轮请求，请等待完成后再发送。"},
        )
    if body.model_id and body.model_id.strip():
        try:
            resolve_whitelisted_model_override(settings.data_dir, body.model_id)
        except ValueError as exc:
            raise HTTPException(
                status_code=422,
                detail={"code": "invalid_model_id", "message": str(exc)},
            ) from exc

    active_turn = extraction_job_manager.get_active_session_turn(settings.data_dir, session_id)
    if active_turn is not None:
        raise _raise_lock_conflict_http(ExtractionLockConflictError(active_turn))

    turn_id = f"{session_id}-turn-{uuid.uuid4().hex[:6]}"
    try:
        extraction_job_manager.preregister_session_turn(
            settings.data_dir,
            session_id,
            turn_id,
            {
                "job_id": turn_id,
                "session_id": session_id,
                "domain_id": sess.get("domain_id") or "",
                "domain_name": sess.get("domain_name") or "",
                "mode": sess.get("mode") or "incremental",
                "topic": clean_text[:80],
                "stage": "initializing",
                "stage_label": "正在启动建本体轮次",
                "proposed_by": actor.name,
            },
        )
    except ExtractionLockConflictError as exc:
        raise _raise_lock_conflict_http(exc) from exc

    event_queue: queue.Queue[tuple[str, dict[str, Any]] | None] = queue.Queue()

    def _on_event(ev_type: str, payload: dict[str, Any]) -> None:
        event_queue.put((ev_type, payload))

    def _worker() -> None:
        try:
            process_session_message(
                data_dir=settings.data_dir,
                corpus_dir=settings.corpus_dir,
                repo_root=settings.repo_root,
                actor=actor,
                session_id=session_id,
                content=clean_text,
                action=body.action,
                selected_candidate_ids=body.selected_candidate_ids,
                model_id=body.model_id,
                direct_bypass=body.direct_bypass,
                stub_mode=body.stub_mode,
                stub_delay_ms=body.stub_delay_ms,
                on_event=_on_event,
                turn_id=turn_id,
            )
        except ExtractionLockConflictError as exc:
            event_queue.put(
                (
                    "error",
                    {
                        "status": 409,
                        "code": "extraction_lock_busy",
                        "message": str(exc),
                        "running_job": exc.running_job,
                    },
                )
            )
        except Exception as exc:  # noqa: BLE001
            latest = None
            try:
                latest = get_extraction_session_record(settings.data_dir, session_id)
            except Exception:  # noqa: BLE001
                latest = None
            event_queue.put(
                (
                    "error",
                    {
                        "status": 500,
                        "code": "extraction_turn_failed",
                        "message": str(exc),
                        "session": latest,
                    },
                )
            )
        finally:
            extraction_job_manager.release_external_turn_lock(turn_id)
            event_queue.put(None)

    try:
        threading.Thread(
            target=_worker,
            name=f"ext-sess-stream-{session_id}",
            daemon=True,
        ).start()
    except Exception:
        extraction_job_manager.release_external_turn_lock(turn_id)
        raise

    def _sse_iter() -> Iterator[str]:
        completed = False
        try:
            while True:
                try:
                    item = event_queue.get(timeout=15.0)
                except queue.Empty:
                    yield ": heartbeat\n\n"
                    continue
                if item is None:
                    completed = True
                    break
                ev_type, payload = item
                yield f"event: {ev_type}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"
        finally:
            if not completed:
                extraction_job_manager.cancel_session_turn(settings.data_dir, session_id)

    return StreamingResponse(
        _sse_iter(),
        media_type="text/event-stream",
        headers=SSE_RESPONSE_HEADERS,
    )


@router.post("/extraction/sessions/{session_id}/stop")
def post_stop_extraction_session(
    session_id: str,
    actor: ActorContext = Depends(get_actor_context),
    settings: WorkbenchSettings = Depends(get_settings),
) -> dict[str, Any]:
    """Explicitly stop an in-flight builder session turn, persist stopped status, and clear `extracting` state."""
    try:
        existing = get_extraction_session_record(settings.data_dir, session_id)
        ensure_session_owner(existing.get("created_by"), actor, settings, resource_label="建本体会话")
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "invalid_session_id", "message": str(exc)},
        ) from exc
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=404,
            detail={"code": "session_not_found", "message": str(exc)},
        ) from exc

    was_running = extraction_job_manager.cancel_session_turn(
        settings.data_dir,
        session_id,
        wait_timeout=5.0,
    )
    still_active = extraction_job_manager.is_session_turn_active(
        settings.data_dir,
        session_id,
    )
    latest = (
        get_extraction_session_record(settings.data_dir, session_id)
        if still_active
        else force_stop_stale_session_record(settings.data_dir, session_id)
    )
    return {
        "stopped": not still_active,
        "stopping": still_active,
        "was_running": was_running,
        "session_id": session_id,
        "session": latest,
    }


@router.post("/extraction/sessions/{session_id}/submit", status_code=status.HTTP_201_CREATED)
def post_submit_extraction_session_draft(
    session_id: str,
    body: ExtractionSessionSubmitRequest,
    settings: WorkbenchSettings = Depends(get_settings),
    actor: ActorContext = Depends(get_actor_context),
) -> dict[str, Any]:
    """Explicitly submit the session's private draft to `变更与发版` (`draft_for_audit`), running G01–G10 dangling check."""
    try:
        existing = get_extraction_session_record(settings.data_dir, session_id)
        ensure_session_owner(existing.get("created_by"), actor, settings, resource_label="建本体会话")
        return submit_session_draft(
            data_dir=settings.data_dir,
            corpus_dir=settings.corpus_dir,
            actor=actor,
            session_id=session_id,
            excluded_codes=body.excluded_codes,
            title=body.title,
            draft_label=body.draft_label,
            stub_mode=_is_offline_env(),
        )
    except GateBlockedError as exc:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "gate_blocked",
                "message": str(exc),
                "excluded_codes": exc.excluded_codes,
                "affected_codes": exc.affected_codes,
                "dependencies": exc.dependencies,
                "gate_report": exc.gate_report.model_dump(mode="json"),
            },
        ) from exc
    except ExtractionSessionStateError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "invalid_session_state", "message": str(exc)},
        ) from exc
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=404,
            detail={"code": "session_not_found", "message": str(exc)},
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "invalid_submit_request", "message": str(exc)},
        ) from exc
