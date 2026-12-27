"""FastAPI v1 router aggregator combining auth, registry, governance, extraction, and QA sub-routers."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from workbench.actor import get_actor_context
from workbench.api.auth_routes import router as auth_router
from workbench.api.extraction_routes import router as extraction_router
from workbench.api.governance_routes import router as governance_router
from workbench.api.literature_routes import router as literature_router
from workbench.api.qa_attachment_routes import router as qa_attachment_router
from workbench.api.qa_routes import router as qa_router
from workbench.api.registry_routes import router as registry_router
from workbench.config import WorkbenchSettings, get_settings


def _require_auth_except_health(
    request: Request,
    settings: WorkbenchSettings = Depends(get_settings),
) -> None:
    if request.url.path.rstrip("/") == "/api/v1/health":
        return
    get_actor_context(
        request=request,
        x_actor_name=None,
        x_actor_email=None,
        settings=settings,
    )


router = APIRouter(prefix="/api/v1")
router.include_router(auth_router)
router.include_router(registry_router, dependencies=[Depends(_require_auth_except_health)])
router.include_router(governance_router, dependencies=[Depends(get_actor_context)])
router.include_router(literature_router, dependencies=[Depends(get_actor_context)])
router.include_router(extraction_router, dependencies=[Depends(get_actor_context)])
router.include_router(qa_router, dependencies=[Depends(get_actor_context)])
router.include_router(qa_attachment_router, dependencies=[Depends(get_actor_context)])
