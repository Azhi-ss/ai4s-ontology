"""API routes for domain literature listing, PDF/JATS XML upload, parsed paragraphs, and PDF preview (§3, ADR 0012, 0015)."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any
from urllib.parse import quote as url_quote

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import FileResponse

from workbench.api.common import ensure_domain_exists
from workbench.config import WorkbenchSettings, get_settings
from workbench.extraction.literature_service import (
    LiteratureUploadTooLargeError,
    LiteratureUploadValidationError,
    list_domain_literature,
    upload_domain_literature,
    validate_domain_slug,
)
from workbench.extraction.session_store import (
    get_extraction_session_dirs,
    get_extraction_session_record,
    is_extraction_session_id,
)
from workbench.qa_engine.literature_reader import (
    LiteratureAccessDeniedError,
    LiteratureNotFoundError,
    read_included_paper,
    resolve_verified_pdf_path,
)
from workbench.qa_engine.sessions import get_session

router = APIRouter()


def _enforce_optional_session_scope(
    data_dir: Path,
    domain_id: str,
    session_id: str | None,
) -> Path | None:
    """When `session_id` is supplied, reject cross-domain literature access outside session scopes.

    Returns the extraction session's `host_vault_dir` if `session_id` is a valid `bld_*` ontology-building session.
    """
    sid = (session_id or "").strip()
    if not sid:
        return None
    if is_extraction_session_id(sid):
        try:
            ext_sess = get_extraction_session_record(data_dir, sid, include_messages=False)
        except ValueError as exc:
            raise HTTPException(
                status_code=400,
                detail={"code": "invalid_session", "message": str(exc)},
            ) from exc
        except FileNotFoundError as exc:
            raise HTTPException(
                status_code=404,
                detail={"code": "session_not_found", "message": str(exc)},
            ) from exc
        sess_did = str(ext_sess.get("domain_id") or "").strip()
        if sess_did and sess_did != domain_id:
            raise HTTPException(
                status_code=403,
                detail={
                    "code": "scope_forbidden",
                    "message": f"越权访问被拒绝：领域 '{domain_id}' 不在当前建本体会话 '{sid}' 已锁定的目标范围内。",
                },
            )
        if not sess_did and domain_id != "pending_cold_start":
            raise HTTPException(
                status_code=403,
                detail={
                    "code": "scope_forbidden",
                    "message": "该冷启动会话尚未锁定目标领域，仅允许读取本会话私有材料箱中的上传文献。",
                },
            )
        return get_extraction_session_dirs(data_dir, sid)["host_vault_dir"]

    try:
        sess = get_session(data_dir, sid)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail={"code": "invalid_session", "message": str(exc)}) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail={"code": "session_not_found", "message": str(exc)}) from exc

    allowed_doms = {
        str(sc.get("domain_id") or "").strip()
        for sc in (sess.get("scopes") or [])
        if isinstance(sc, dict) and str(sc.get("domain_id") or "").strip()
    }
    if not allowed_doms and sess.get("domain_id"):
        allowed_doms.add(str(sess["domain_id"]).strip())

    if domain_id not in allowed_doms:
        raise HTTPException(
            status_code=403,
            detail={
                "code": "scope_forbidden",
                "message": f"越权访问被拒绝：领域 '{domain_id}' 不在当前问答会话已锁定的图谱范围内。",
            },
        )
    return None


@router.get("/domains/{domain_id}/literature")
def get_domain_literature_list(
    domain_id: str,
    settings: WorkbenchSettings = Depends(get_settings),
) -> dict[str, Any]:
    """List registered literature for an existing or cold-start domain."""
    try:
        return list_domain_literature(
            data_dir=settings.data_dir,
            corpus_dir=settings.corpus_dir,
            domain_id=domain_id,
        )
    except LiteratureUploadValidationError as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "invalid_domain_id", "message": str(exc)},
        ) from exc


@router.post("/domains/{domain_id}/literature/upload", status_code=status.HTTP_201_CREATED)
async def post_domain_literature_upload(
    domain_id: str,
    request: Request,
    settings: WorkbenchSettings = Depends(get_settings),
) -> dict[str, Any]:
    """Upload a PDF or JATS XML paper into `corpus_dir/uploaded/<domain_id>/` and register in `literature-manifest.json`."""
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
        return upload_domain_literature(
            data_dir=settings.data_dir,
            corpus_dir=settings.corpus_dir,
            domain_id=domain_id,
            filename=raw_filename,
            content=raw_bytes,
            doi=doi_hint,
            title=title_hint,
            code_number=code_hint,
        )
    except LiteratureUploadTooLargeError as exc:
        raise HTTPException(
            status_code=413,
            detail={"code": "file_too_large", "message": str(exc)},
        ) from exc
    except LiteratureUploadValidationError as exc:
        msg = str(exc)
        code_status = 400 if ("路径" in msg or "非法" in msg) else 422
        raise HTTPException(
            status_code=code_status,
            detail={"code": "upload_validation_failed", "message": msg},
        ) from exc


@router.api_route(
    "/domains/{domain_id}/literature/{source_id}/pdf",
    methods=["GET", "HEAD"],
)
def get_domain_literature_pdf(
    domain_id: str,
    source_id: str,
    session_id: str | None = Query(default=None),
    settings: WorkbenchSettings = Depends(get_settings),
) -> FileResponse:
    """Stream an `included` paper's original PDF inline after strict `Path.resolve()` containment verification."""
    try:
        domain_id = validate_domain_slug(domain_id)
    except LiteratureUploadValidationError as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "invalid_domain_id", "message": str(exc)},
        ) from exc
    extra_vault_dir = _enforce_optional_session_scope(settings.data_dir, domain_id, session_id)
    manifest_file = settings.data_dir / "domains" / domain_id / "literature-manifest.json"
    if not manifest_file.is_file() and extra_vault_dir is None:
        ensure_domain_exists(settings.data_dir, domain_id)

    try:
        entry, resolved_pdf = resolve_verified_pdf_path(
            data_dir=settings.data_dir,
            corpus_dir=settings.corpus_dir,
            domain_id=domain_id,
            source_id=source_id,
            extra_vault_dir=extra_vault_dir,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "invalid_identifier", "message": str(exc)},
        ) from exc
    except LiteratureAccessDeniedError as exc:
        raise HTTPException(
            status_code=403,
            detail={"code": exc.code, "message": str(exc)},
        ) from exc
    except LiteratureNotFoundError as exc:
        raise HTTPException(
            status_code=404,
            detail={"code": exc.code, "message": str(exc)},
        ) from exc

    safe_ascii_name = re.sub(r"[^A-Za-z0-9._-]+", "_", entry.source_id).strip("_") or "paper"
    return FileResponse(
        path=str(resolved_pdf),
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'inline; filename="{safe_ascii_name}.pdf"',
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/domains/{domain_id}/literature/{source_id}")
def get_domain_literature_detail(
    domain_id: str,
    source_id: str,
    location: str | None = Query(default=None),
    quote: str | None = Query(default=None),
    session_id: str | None = Query(default=None),
    settings: WorkbenchSettings = Depends(get_settings),
) -> dict[str, Any]:
    """Return structured chapters/paragraphs and target paragraph index for an `included` domain paper."""
    try:
        domain_id = validate_domain_slug(domain_id)
    except LiteratureUploadValidationError as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "invalid_domain_id", "message": str(exc)},
        ) from exc
    # Allow reading uploaded papers for cold-start domains even before domain.json is created,
    # as long as `domains/<domain_id>/literature-manifest.json` exists!
    extra_vault_dir = _enforce_optional_session_scope(settings.data_dir, domain_id, session_id)
    manifest_file = settings.data_dir / "domains" / domain_id / "literature-manifest.json"
    if not manifest_file.is_file() and extra_vault_dir is None:
        ensure_domain_exists(settings.data_dir, domain_id)

    try:
        detail = read_included_paper(
            data_dir=settings.data_dir,
            domain_id=domain_id,
            source_id=source_id,
            corpus_dir=settings.corpus_dir,
            verify_pdf_on_disk=True,
            location=location,
            quote=quote,
            return_all_blocks=True,
            extra_vault_dir=extra_vault_dir,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "invalid_identifier", "message": str(exc)},
        ) from exc
    except LiteratureAccessDeniedError as exc:
        raise HTTPException(
            status_code=403,
            detail={"code": exc.code, "message": str(exc)},
        ) from exc
    except LiteratureNotFoundError as exc:
        err_payload: dict[str, Any] = {"code": exc.code, "message": str(exc)}
        if exc.unaligned_entry is not None:
            u = exc.unaligned_entry
            err_payload.update(
                {
                    "source_id": u.source_id,
                    "code_number": u.code_number,
                    "title": u.title,
                    "doi": u.doi,
                    "reason": u.reason,
                }
            )
        raise HTTPException(status_code=404, detail=err_payload) from exc

    if session_id and detail.get("pdf_url"):
        detail["pdf_url"] = f"{detail['pdf_url']}?session_id={url_quote(session_id.strip(), safe='')}"
    return detail
