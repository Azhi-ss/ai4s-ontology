"""Shared FastAPI route dependencies, multipart upload parsing, and response helpers."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from fastapi import HTTPException, Request

from workbench.extraction.literature_service import (
    MAX_LITERATURE_UPLOAD_BYTES,
    LiteratureUploadTooLargeError,
    LiteratureUploadValidationError,
    validate_domain_slug,
)
from workbench.governance.release_service import recommend_next_version
from workbench.governance.store import read_domain_meta

SSE_RESPONSE_HEADERS: dict[str, str] = {
    "Cache-Control": "no-cache",
    "Connection": "keep-alive",
    "X-Accel-Buffering": "no",
}


@dataclass(frozen=True)
class ParsedLiteratureUpload:
    filename: str
    content: bytes
    doi: str | None
    title: str | None
    code_number: str | None


def ensure_domain_exists(data_dir: Path, domain_id: str) -> dict[str, Any]:
    """Read domain.json or translate missing/invalid domain errors into HTTP 404/400."""
    try:
        return read_domain_meta(data_dir, domain_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def require_valid_domain_id(domain_id: str) -> str:
    """Validate domain slug or raise HTTP 400 with structured error detail."""
    try:
        return validate_domain_slug(domain_id)
    except LiteratureUploadValidationError as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "invalid_domain_id", "message": str(exc)},
        ) from exc


def validate_optional_domain_id(domain_id: str | None) -> str | None:
    """Validate optional query/body domain_id when non-empty."""
    if not domain_id or not domain_id.strip():
        return None
    return require_valid_domain_id(domain_id)


def attachment_headers(filename: str, download: bool) -> dict[str, str]:
    """Build optional Content-Disposition download header."""
    if not download:
        return {}
    return {"Content-Disposition": f'attachment; filename="{filename}"'}


async def read_upload_stream_limited(
    upload: Any,
    *,
    max_bytes: int,
    chunk_size: int = 65536,
) -> bytes:
    """Stream-read an uploaded file in fixed chunks and abort with HTTP 413 immediately if `max_bytes` is exceeded (P2-1)."""
    buf = bytearray()
    total = 0
    while True:
        chunk = await upload.read(chunk_size)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise HTTPException(
                status_code=413,
                detail={
                    "code": "file_too_large",
                    "message": f"上传文件大小超过上限（最大 {max_bytes // (1024 * 1024)} MB）。",
                },
            )
        buf.extend(chunk)
    return bytes(buf)


async def parse_literature_multipart_upload(
    request: Request,
    *,
    max_bytes: int = MAX_LITERATURE_UPLOAD_BYTES,
) -> ParsedLiteratureUpload:
    """Validate multipart/form-data upload and stream-read `file` bytes with strict memory cap."""
    content_type = (request.headers.get("content-type") or "").lower()
    if "multipart/form-data" not in content_type:
        raise HTTPException(
            status_code=400,
            detail={
                "code": "multipart_required",
                "message": "请使用 multipart/form-data 上传文献文件（字段名 `file`）。",
            },
        )
    form = await request.form()
    upload = form.get("file")
    if upload is None or not hasattr(upload, "read"):
        raise HTTPException(
            status_code=400,
            detail={"code": "missing_file", "message": "表单中缺少上传文件字段 `file`。"},
        )
    raw_bytes = await read_upload_stream_limited(upload, max_bytes=max_bytes)
    return ParsedLiteratureUpload(
        filename=str(getattr(upload, "filename", None) or "").strip(),
        content=raw_bytes,
        doi=str(form.get("doi") or "").strip() or None,
        title=str(form.get("title") or "").strip() or None,
        code_number=str(form.get("code_number") or "").strip() or None,
    )


def translate_literature_upload_error(exc: Exception) -> HTTPException:
    """Map literature upload validation/size errors into deterministic HTTPException responses."""
    if isinstance(exc, LiteratureUploadTooLargeError):
        return HTTPException(
            status_code=413,
            detail={"code": "file_too_large", "message": str(exc)},
        )
    msg = str(exc)
    code_status = 400 if ("路径" in msg or "非法" in msg) else 422
    return HTTPException(
        status_code=code_status,
        detail={"code": "upload_validation_failed", "message": msg},
    )


def recommended_versions_list(head_version: str) -> list[str]:
    """Return ordered list of suggested next release versions."""
    if head_version.strip() == "0.0.0":
        return ["0.1.0", "0.0.1", "1.0.0"]
    v_patch = recommend_next_version(head_version, bump="patch")
    v_minor = recommend_next_version(head_version, bump="minor")
    out = [v_patch]
    if v_minor != v_patch:
        out.append(v_minor)
    return out
