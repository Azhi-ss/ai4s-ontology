"""FastAPI routes for per-account, per-session QA file attachments (`/api/v1/agent/attachments`)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status

from workbench.actor import (
    ActorContext,
    ensure_session_owner,
    get_actor_context,
    resolve_storage_owner_key,
)
from workbench.api.common import read_upload_stream_limited
from workbench.config import WorkbenchSettings, get_settings
from workbench.extraction.attachment_parser import MAX_AGENT_ATTACHMENT_BYTES
from workbench.qa_engine.qa_attachments import (
    AttachmentTooLargeError,
    AttachmentValidationError,
    delete_all_qa_session_attachments,
    delete_qa_attachment,
    list_qa_attachments,
    save_qa_attachment,
    validate_attachment_id,
    validate_qa_attachment_session_id,
)
from workbench.qa_engine.sessions import get_session

router = APIRouter()


def _verify_existing_qa_session_owner(
    settings: WorkbenchSettings,
    actor: ActorContext,
    qa_session_id: str,
) -> None:
    """If a persisted QA session with `qa_session_id` already exists, enforce strict ownership."""
    try:
        sess = get_session(settings.data_dir, qa_session_id)
    except FileNotFoundError:
        return
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "invalid_session_id", "message": str(exc)},
        ) from exc
    ensure_session_owner(sess.get("created_by"), actor, settings, resource_label="QA 对话")


@router.post("/agent/attachments", status_code=status.HTTP_201_CREATED)
async def post_qa_attachment(
    request: Request,
    actor: ActorContext = Depends(get_actor_context),
    settings: WorkbenchSettings = Depends(get_settings),
) -> dict[str, Any]:
    """Upload a multi-format document (PDF/XML/MD/TXT/CSV/JSON/HTML/DOCX) scoped to `(owner, qa_session_id)`."""
    content_type = (request.headers.get("content-type") or "").lower()
    if "multipart/form-data" not in content_type:
        raise HTTPException(
            status_code=400,
            detail={"code": "multipart_required", "message": "请使用 multipart/form-data 上传文件（字段名 `file`）。"},
        )
    form = await request.form()
    upload = form.get("file")
    if upload is None or not hasattr(upload, "read"):
        raise HTTPException(
            status_code=400,
            detail={"code": "missing_file", "message": "表单中缺少上传文件字段 `file`。"},
        )
    qa_session_id = str(form.get("qa_session_id") or form.get("session_id") or "").strip()
    try:
        sid = validate_qa_attachment_session_id(qa_session_id)
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "invalid_session_id", "message": str(exc)},
        ) from exc

    _verify_existing_qa_session_owner(settings, actor, sid)
    owner_key = resolve_storage_owner_key(actor, settings)
    filename = str(getattr(upload, "filename", None) or "").strip()
    raw_bytes = await read_upload_stream_limited(upload, max_bytes=MAX_AGENT_ATTACHMENT_BYTES)

    try:
        record, all_items = save_qa_attachment(
            data_dir=settings.data_dir,
            owner_key=owner_key,
            qa_session_id=sid,
            filename=filename,
            content=raw_bytes,
        )
    except AttachmentTooLargeError as exc:
        raise HTTPException(
            status_code=413,
            detail={"code": "file_too_large", "message": str(exc)},
        ) from exc
    except AttachmentValidationError as exc:
        msg = str(exc)
        code_status = 400 if ("非法" in msg or "路径" in msg) else 422
        raise HTTPException(
            status_code=code_status,
            detail={"code": "attachment_validation_failed", "message": msg},
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "invalid_attachment_request", "message": str(exc)},
        ) from exc

    return {
        "ok": True,
        "qa_session_id": sid,
        "attachment": record,
        "attachments": all_items,
    }


@router.get("/agent/attachments/{qa_session_id}")
def get_qa_attachments_list(
    qa_session_id: str,
    actor: ActorContext = Depends(get_actor_context),
    settings: WorkbenchSettings = Depends(get_settings),
) -> dict[str, Any]:
    """List attachments owned by the current authenticated account for `qa_session_id`."""
    try:
        sid = validate_qa_attachment_session_id(qa_session_id)
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "invalid_session_id", "message": str(exc)},
        ) from exc
    _verify_existing_qa_session_owner(settings, actor, sid)
    owner_key = resolve_storage_owner_key(actor, settings)
    return {
        "qa_session_id": sid,
        "attachments": list_qa_attachments(settings.data_dir, owner_key, sid),
    }


@router.delete("/agent/attachments/{qa_session_id}")
def delete_qa_session_attachments_route(
    qa_session_id: str,
    actor: ActorContext = Depends(get_actor_context),
    settings: WorkbenchSettings = Depends(get_settings),
) -> dict[str, Any]:
    """Delete all uploaded attachments on disk for `(current_owner, qa_session_id)`."""
    try:
        sid = validate_qa_attachment_session_id(qa_session_id)
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "invalid_session_id", "message": str(exc)},
        ) from exc
    _verify_existing_qa_session_owner(settings, actor, sid)
    owner_key = resolve_storage_owner_key(actor, settings)
    removed = delete_all_qa_session_attachments(settings.data_dir, owner_key, sid)
    return {"ok": True, "qa_session_id": sid, "removed": removed}


@router.delete("/agent/attachments/{qa_session_id}/{attachment_id}")
def delete_single_qa_attachment_route(
    qa_session_id: str,
    attachment_id: str,
    actor: ActorContext = Depends(get_actor_context),
    settings: WorkbenchSettings = Depends(get_settings),
) -> dict[str, Any]:
    """Delete a single uploaded attachment for `(current_owner, qa_session_id)`."""
    try:
        sid = validate_qa_attachment_session_id(qa_session_id)
        aid = validate_attachment_id(attachment_id)
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "invalid_identifier", "message": str(exc)},
        ) from exc
    _verify_existing_qa_session_owner(settings, actor, sid)
    owner_key = resolve_storage_owner_key(actor, settings)
    remaining = delete_qa_attachment(settings.data_dir, owner_key, sid, aid)
    return {"ok": True, "qa_session_id": sid, "attachment_id": aid, "attachments": remaining}
