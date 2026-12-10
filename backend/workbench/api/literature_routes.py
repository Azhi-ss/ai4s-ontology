"""Read-only API routes for `included` paper parsed paragraphs and sandboxed PDF inline preview (§3, ADR 0012, 0015)."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any
from urllib.parse import quote as url_quote

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse

from workbench.api.common import ensure_domain_exists
from workbench.config import WorkbenchSettings, get_settings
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
) -> None:
    """When `session_id` is supplied, reject cross-domain literature access outside session scopes."""
    sid = (session_id or "").strip()
    if not sid:
        return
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
    ensure_domain_exists(settings.data_dir, domain_id)
    _enforce_optional_session_scope(settings.data_dir, domain_id, session_id)

    try:
        entry, resolved_pdf = resolve_verified_pdf_path(
            data_dir=settings.data_dir,
            corpus_dir=settings.corpus_dir,
            domain_id=domain_id,
            source_id=source_id,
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
    ensure_domain_exists(settings.data_dir, domain_id)
    _enforce_optional_session_scope(settings.data_dir, domain_id, session_id)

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
