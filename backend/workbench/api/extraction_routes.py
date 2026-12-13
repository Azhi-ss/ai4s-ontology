"""FastAPI routes for 4-source academic search, single-instance online extraction jobs, and multi-turn ontology-building sessions."""

from __future__ import annotations

import json
import os
import queue
import threading
from typing import Any, Iterator, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from workbench.actor import ActorContext, get_actor_context
from workbench.config import WorkbenchSettings, get_settings
from workbench.extraction.academic_search import parallel_academic_search
from workbench.extraction.job_manager import (
    ExtractionLockConflictError,
    extraction_job_manager,
)
from workbench.extraction.literature_service import (
    LiteratureUploadTooLargeError,
    LiteratureUploadValidationError,
    validate_domain_slug,
)
from workbench.extraction.session_service import (
    ExtractionSessionStateError,
    ExtractionTargetLockedError,
    TurnAction,
    classify_session_turn_intent,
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

router = APIRouter()


def _is_offline_env() -> bool:
    return (os.environ.get("ONTOLOGY_LLM_OFFLINE") or "").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }


def _raise_lock_conflict_http(exc: ExtractionLockConflictError) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail={
            "code": "extraction_lock_busy",
            "message": str(exc),
            "running_job": {
                "job_id": exc.running_job.get("job_id"),
                "session_id": exc.running_job.get("session_id"),
                "domain_id": exc.running_job.get("domain_id"),
                "domain_name": exc.running_job.get("domain_name"),
                "mode": exc.running_job.get("mode"),
                "topic": exc.running_job.get("topic"),
                "stage": exc.running_job.get("stage"),
                "stage_label": exc.running_job.get("stage_label"),
                "started_at": exc.running_job.get("started_at"),
            },
        },
    )


class AcademicSearchRequest(BaseModel):
    query: str
    domain_id: str | None = None
    limit: int = Field(default=8, ge=1, le=25)
    stub_mode: bool = False


class ExtractionJobCreateRequest(BaseModel):
    mode: Literal["incremental", "cold_start"] = "incremental"
    domain_id: str
    domain_name: str | None = None
    baseline_version: str | None = None
    topic: str
    scope_boundary: str = ""
    selected_source_ids: list[str] = Field(default_factory=list)
    selected_search_candidates: list[dict[str, Any]] = Field(default_factory=list)
    allow_auto_search: bool = True
    draft_label: str | None = None
    stub_mode: bool = False
    stub_delay_ms: int | None = Field(default=None, ge=0, le=30000)


class ExtractionSessionCreateRequest(BaseModel):
    mode: Literal["incremental", "cold_start"] = "incremental"
    domain_id: str | None = None
    domain_name: str | None = None
    baseline_version: str | None = None
    title: str | None = None


class ExtractionSessionPatchRequest(BaseModel):
    mode: Literal["incremental", "cold_start"] | None = None
    domain_id: str | None = None
    domain_name: str | None = None
    baseline_version: str | None = None
    title: str | None = None
    selected_candidate_ids: list[str] | None = None
    excluded_codes: list[str] | None = None


class ExtractionSessionMessageRequest(BaseModel):
    content: str = ""
    action: TurnAction = "auto"
    selected_candidate_ids: list[str] | None = None
    direct_bypass: bool = False
    stub_mode: bool = False
    stub_delay_ms: int | None = Field(default=None, ge=0, le=30000)


class ExtractionSessionSubmitRequest(BaseModel):
    excluded_codes: list[str] | None = None
    title: str | None = None
    draft_label: str | None = None


@router.post("/extraction/search-papers")
def post_extraction_search_papers(
    body: AcademicSearchRequest,
    settings: WorkbenchSettings = Depends(get_settings),
) -> dict[str, Any]:
    """Parallel 4-source open academic search (OpenAlex + Europe PMC + Crossref + arXiv) deduplicated by DOI."""
    manifest = None
    if body.domain_id and body.domain_id.strip():
        try:
            did = validate_domain_slug(body.domain_id)
            manifest = read_literature_manifest(settings.data_dir, did)
        except LiteratureUploadValidationError as exc:
            raise HTTPException(
                status_code=400,
                detail={"code": "invalid_domain_id", "message": str(exc)},
            ) from exc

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
    limit: int = Query(default=25, ge=1, le=100),
    settings: WorkbenchSettings = Depends(get_settings),
) -> dict[str, Any]:
    """List recent online extraction jobs and current active mutex holder (if any)."""
    did = None
    if domain_id and domain_id.strip():
        try:
            did = validate_domain_slug(domain_id)
        except LiteratureUploadValidationError as exc:
            raise HTTPException(
                status_code=400,
                detail={"code": "invalid_domain_id", "message": str(exc)},
            ) from exc

    jobs = extraction_job_manager.list_jobs(settings.data_dir, domain_id=did, limit=limit)
    active = extraction_job_manager.get_active_job_summary(settings.data_dir)
    return {
        "active_job": active,
        "jobs": jobs,
    }


@router.get("/extraction/jobs/{job_id}")
def get_extraction_job_detail(
    job_id: str,
    settings: WorkbenchSettings = Depends(get_settings),
) -> dict[str, Any]:
    """Poll real-time status, stage progress, papers, review rounds, metrics, and resulting draft_id for a job."""
    try:
        job = extraction_job_manager.get_job(settings.data_dir, job_id)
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
    settings: WorkbenchSettings = Depends(get_settings),
) -> dict[str, Any]:
    """Cancel a running online extraction job and immediately release the global mutex lock."""
    try:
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
    settings: WorkbenchSettings = Depends(get_settings),
) -> dict[str, Any]:
    """List multi-turn ontology-building sessions stored in SQLite."""
    did = None
    if domain_id and domain_id.strip():
        try:
            did = validate_domain_slug(domain_id)
        except LiteratureUploadValidationError as exc:
            raise HTTPException(
                status_code=400,
                detail={"code": "invalid_domain_id", "message": str(exc)},
            ) from exc
    sessions = list_extraction_session_records(settings.data_dir, domain_id=did, limit=limit)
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
        code_status = 400 if ("非法" in msg or "不支持" in msg) else 422
        raise HTTPException(
            status_code=code_status,
            detail={"code": "invalid_session_target", "message": msg},
        ) from exc


@router.get("/extraction/sessions/{session_id}")
def get_extraction_session_detail(
    session_id: str,
    settings: WorkbenchSettings = Depends(get_settings),
) -> dict[str, Any]:
    """Fetch full multi-turn session detail including messages, candidate papers, materials, and private draft."""
    try:
        sess = get_extraction_session_record(settings.data_dir, session_id)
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
    settings: WorkbenchSettings = Depends(get_settings),
) -> dict[str, Any]:
    """Update target before lock (409 after lock), title, checked candidate papers, or excluded term codes."""
    try:
        updated = patch_ontology_build_session(
            settings.data_dir,
            session_id,
            mode=body.mode,
            domain_id=body.domain_id,
            domain_name=body.domain_name,
            baseline_version=body.baseline_version,
            title=body.title,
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
        code_status = 400 if "非法" in msg else 422
        raise HTTPException(
            status_code=code_status,
            detail={"code": "invalid_session_patch", "message": msg},
        ) from exc


@router.delete("/extraction/sessions/{session_id}")
def delete_extraction_session_route(
    session_id: str,
    settings: WorkbenchSettings = Depends(get_settings),
) -> dict[str, Any]:
    """Delete a multi-turn ontology-building session and its isolated workspace."""
    try:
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
    settings: WorkbenchSettings = Depends(get_settings),
) -> dict[str, Any]:
    """Upload a local PDF/JATS XML paper and attach it directly to the session's material box and candidates."""
    content_type = (request.headers.get("content-type") or "").lower()
    if "multipart/form-data" not in content_type:
        raise HTTPException(
            status_code=400,
            detail={"code": "multipart_required", "message": "请使用 multipart/form-data 上传文献文件（字段名 `file`）。"},
        )
    form = await request.form()
    upload = form.get("file")
    if upload is None or not hasattr(upload, "read"):
        raise HTTPException(
            status_code=400,
            detail={"code": "missing_file", "message": "表单中缺少上传文件字段 `file`。"},
        )

    raw_bytes = await upload.read()
    raw_filename = str(getattr(upload, "filename", None) or "").strip()
    doi_hint = str(form.get("doi") or "").strip() or None
    title_hint = str(form.get("title") or "").strip() or None
    code_hint = str(form.get("code_number") or "").strip() or None

    try:
        return upload_session_literature(
            data_dir=settings.data_dir,
            corpus_dir=settings.corpus_dir,
            session_id=session_id,
            filename=raw_filename,
            content=raw_bytes,
            doi=doi_hint,
            title=title_hint,
            code_number=code_hint,
        )
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=404,
            detail={"code": "session_not_found", "message": str(exc)},
        ) from exc
    except LiteratureUploadTooLargeError as exc:
        raise HTTPException(
            status_code=413,
            detail={"code": "file_too_large", "message": str(exc)},
        ) from exc
    except (LiteratureUploadValidationError, ValueError) as exc:
        msg = str(exc)
        code_status = 400 if ("路径" in msg or "非法" in msg) else 422
        raise HTTPException(
            status_code=code_status,
            detail={"code": "upload_validation_failed", "message": msg},
        ) from exc


@router.post("/extraction/sessions/{session_id}/messages")
def post_extraction_session_message(
    session_id: str,
    body: ExtractionSessionMessageRequest,
    settings: WorkbenchSettings = Depends(get_settings),
    actor: ActorContext = Depends(get_actor_context),
) -> dict[str, Any]:
    """Execute a conversational turn (paper search/selection, initial FreeHand build, or oral refinement) and return JSON."""
    try:
        return process_session_message(
            data_dir=settings.data_dir,
            corpus_dir=settings.corpus_dir,
            repo_root=settings.repo_root,
            actor=actor,
            session_id=session_id,
            content=body.content,
            action=body.action,
            selected_candidate_ids=body.selected_candidate_ids,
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

    intent = classify_session_turn_intent(
        sess,
        user_text=clean_text,
        action=body.action,
        direct_bypass=body.direct_bypass,
    )
    if intent in ("start_extraction", "refine"):
        active = extraction_job_manager.get_active_job_summary(settings.data_dir)
        if active is not None:
            raise _raise_lock_conflict_http(ExtractionLockConflictError(active))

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
                direct_bypass=body.direct_bypass,
                stub_mode=body.stub_mode,
                stub_delay_ms=body.stub_delay_ms,
                on_event=_on_event,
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
            event_queue.put(None)

    threading.Thread(
        target=_worker,
        name=f"ext-sess-stream-{session_id}",
        daemon=True,
    ).start()

    def _sse_iter() -> Iterator[str]:
        while True:
            try:
                item = event_queue.get(timeout=15.0)
            except queue.Empty:
                yield ": heartbeat\n\n"
                continue
            if item is None:
                break
            ev_type, payload = item
            yield f"event: {ev_type}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"

    return StreamingResponse(
        _sse_iter(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/extraction/sessions/{session_id}/submit", status_code=status.HTTP_201_CREATED)
def post_submit_extraction_session_draft(
    session_id: str,
    body: ExtractionSessionSubmitRequest,
    settings: WorkbenchSettings = Depends(get_settings),
    actor: ActorContext = Depends(get_actor_context),
) -> dict[str, Any]:
    """Explicitly submit the session's private draft to `变更与发版` (`draft_for_audit`), running G01–G10 dangling check."""
    try:
        return submit_session_draft(
            data_dir=settings.data_dir,
            corpus_dir=settings.corpus_dir,
            actor=actor,
            session_id=session_id,
            excluded_codes=body.excluded_codes,
            title=body.title,
            draft_label=body.draft_label,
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
