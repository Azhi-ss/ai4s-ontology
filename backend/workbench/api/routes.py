"""FastAPI v1 router aggregator combining registry, governance, and QA sub-routers."""

from __future__ import annotations

from fastapi import APIRouter

from workbench.api.extraction_routes import router as extraction_router
from workbench.api.governance_routes import router as governance_router
from workbench.api.literature_routes import router as literature_router
from workbench.api.module_routes import router as module_router
from workbench.api.qa_routes import router as qa_router
from workbench.api.registry_routes import router as registry_router

router = APIRouter(prefix="/api/v1")
router.include_router(registry_router)
router.include_router(governance_router)
router.include_router(literature_router)
router.include_router(module_router)
router.include_router(extraction_router)
router.include_router(qa_router)
