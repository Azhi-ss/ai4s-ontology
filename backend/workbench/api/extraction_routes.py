"""FastAPI routes for 4-source academic search and single-instance online ontology extraction jobs (Q8, EXTRACTION-SPEC §8)."""

from __future__ import annotations

import os
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field

from workbench.actor import ActorContext, get_actor_context
from workbench.config import WorkbenchSettings, get_settings
from workbench.extraction.academic_search import parallel_academic_search
from workbench.extraction.job_manager import (
    ExtractionLockConflictError,
    extraction_job_manager,
)
from workbench.extraction.literature_service import (
    LiteratureUploadValidationError,
    validate_domain_slug,
)
from workbench.governance.store import read_literature_manifest

router = APIRouter()


def _is_offline_env() -> bool:
    return (os.environ.get("ONTOLOGY_LLM_OFFLINE") or "").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }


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
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "extraction_lock_busy",
                "message": str(exc),
                "running_job": {
                    "job_id": exc.running_job.get("job_id"),
                    "domain_id": exc.running_job.get("domain_id"),
                    "domain_name": exc.running_job.get("domain_name"),
                    "mode": exc.running_job.get("mode"),
                    "topic": exc.running_job.get("topic"),
                    "stage": exc.running_job.get("stage"),
                    "stage_label": exc.running_job.get("stage_label"),
                    "started_at": exc.running_job.get("started_at"),
                },
            },
        ) from exc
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
