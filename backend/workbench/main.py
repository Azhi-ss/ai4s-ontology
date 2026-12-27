"""FastAPI application entry point with API routes and SPA static hosting."""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import AsyncIterator

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

from workbench.api.routes import router as api_router
from workbench.auth import SlidingWindowRateLimiter, ensure_bootstrap_admin
from workbench.auth_migration import claim_legacy_unowned_sessions
from workbench.config import WorkbenchSettings, get_settings
from workbench.governance.store import get_db_connection, init_sqlite_db, sync_all_fts
from workbench.http_middleware import (
    AuthBoundaryMiddleware,
    ImmutableStaticFiles,
    SSEAwareGZipMiddleware,
)

_NON_SPA_EXACT_PATHS = frozenset({"api", "docs", "redoc", "openapi.json"})
_NON_SPA_PREFIXES = ("api/", "docs/", "redoc/")
_ICON_STATIC_FILENAMES = frozenset({"favicon.svg", "logo.svg"})


def create_app(settings: WorkbenchSettings | None = None) -> FastAPI:
    """Create and configure the AI4S Ontology FastAPI application."""
    cfg = settings or get_settings()
    settings_provider = (lambda: cfg) if settings is not None else get_settings

    @asynccontextmanager
    async def _lifespan(_app: FastAPI) -> AsyncIterator[None]:
        active_cfg = settings_provider()
        if active_cfg.auth_enabled:
            ensure_bootstrap_admin(active_cfg)
            claim_legacy_unowned_sessions(active_cfg.data_dir)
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
        claim_legacy_unowned_sessions(cfg.data_dir)

    app = FastAPI(
        title="AI4S Ontology",
        version="0.1.0",
        description="Cross-industry Ontology Registry, Governance, Plugin Host & QA Engine",
        lifespan=_lifespan,
        docs_url=None if cfg.auth_enabled else "/docs",
        redoc_url=None if cfg.auth_enabled else "/redoc",
        openapi_url=None if cfg.auth_enabled else "/openapi.json",
    )
    app.state.auth_rate_limiter = SlidingWindowRateLimiter(max_attempts=10, window_seconds=60.0)
    if settings is not None:
        app.dependency_overrides[get_settings] = lambda: cfg

    # Middleware order (inner -> outer): AuthBoundary -> SSEAwareGZip -> CORS
    app.add_middleware(AuthBoundaryMiddleware, settings_provider=settings_provider)
    app.add_middleware(SSEAwareGZipMiddleware, minimum_size=500)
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
            app.mount(
                "/assets",
                ImmutableStaticFiles(directory=str(assets_dir)),
                name="spa-assets",
            )

        index_html = dist_dir / "index.html"
        dist_resolved = dist_dir.resolve()
        index_resolved = index_html.resolve()

        @app.api_route("/{full_path:path}", methods=["GET", "HEAD"], include_in_schema=False)
        def serve_spa(full_path: str) -> FileResponse:
            clean_path = full_path.strip("/")
            if clean_path in _NON_SPA_EXACT_PATHS or clean_path.startswith(_NON_SPA_PREFIXES):
                raise HTTPException(status_code=404, detail="Endpoint not found")
            if clean_path:
                candidate = (dist_resolved / clean_path).resolve()
                if candidate.is_relative_to(dist_resolved) and candidate.is_file():
                    if candidate == index_resolved or candidate.suffix.lower() == ".html":
                        return FileResponse(
                            str(candidate),
                            headers={"Cache-Control": "no-cache"},
                        )
                    if candidate.name in _ICON_STATIC_FILENAMES:
                        return FileResponse(
                            str(candidate),
                            headers={"Cache-Control": "public, max-age=86400"},
                        )
                    return FileResponse(str(candidate))
            if index_html.exists():
                return FileResponse(
                    str(index_html),
                    headers={"Cache-Control": "no-cache"},
                )
            raise HTTPException(status_code=404, detail="Frontend build index.html not found")

    return app


app = create_app()
