"""FastAPI application entry point with API routes and SPA static hosting."""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import AsyncIterator

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from workbench.api.routes import router as api_router
from workbench.auth import SlidingWindowRateLimiter, ensure_bootstrap_admin
from workbench.config import WorkbenchSettings, get_settings
from workbench.governance.store import get_db_connection, init_sqlite_db, sync_all_fts


def create_app(settings: WorkbenchSettings | None = None) -> FastAPI:
    """Create and configure the Ontology Workbench FastAPI application."""
    cfg = settings or get_settings()

    @asynccontextmanager
    async def _lifespan(_app: FastAPI) -> AsyncIterator[None]:
        active_cfg = settings or get_settings()
        if active_cfg.auth_enabled:
            ensure_bootstrap_admin(active_cfg)
        if active_cfg.data_dir.exists() and (active_cfg.data_dir / "domains").exists():
            sqlite_path = init_sqlite_db(active_cfg.data_dir)
            with get_db_connection(sqlite_path) as conn:
                row = conn.execute("SELECT COUNT(*) FROM fts_terms").fetchone()
                count = int(row[0]) if row else 0
            if count == 0:
                sync_all_fts(active_cfg.data_dir)
        yield

    if cfg.auth_enabled:
        ensure_bootstrap_admin(cfg)

    app = FastAPI(
        title="Ontology Workbench",
        version="0.1.0",
        description="Cross-industry Ontology Registry, Governance, Plugin Host & QA Engine",
        lifespan=_lifespan,
    )
    app.state.auth_rate_limiter = SlidingWindowRateLimiter(max_attempts=10, window_seconds=60.0)
    if settings is not None:
        app.dependency_overrides[get_settings] = lambda: cfg
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://127.0.0.1:5173",
            "http://localhost:5173",
            "http://127.0.0.1:4173",
            "http://localhost:4173",
        ],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.include_router(api_router)

    dist_dir = cfg.frontend_dist_dir
    if dist_dir is not None and dist_dir.exists():
        assets_dir = dist_dir / "assets"
        if assets_dir.exists():
            app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="spa-assets")

        index_html = dist_dir / "index.html"
        dist_resolved = dist_dir.resolve()

        @app.get("/{full_path:path}", include_in_schema=False)
        def serve_spa(full_path: str) -> FileResponse:
            if full_path.startswith("api/"):
                raise HTTPException(status_code=404, detail="API endpoint not found")
            if full_path:
                candidate = (dist_resolved / full_path).resolve()
                if (
                    str(candidate).startswith(str(dist_resolved))
                    and candidate.is_file()
                ):
                    return FileResponse(str(candidate))
            if index_html.exists():
                return FileResponse(str(index_html))
            raise HTTPException(status_code=404, detail="Frontend build index.html not found")

    return app


app = create_app()
