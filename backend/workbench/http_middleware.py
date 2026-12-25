"""ASGI middlewares for SSE-safe GZip compression, immutable asset caching, and auth boundaries."""

from __future__ import annotations

import inspect
from collections.abc import Callable

from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.datastructures import Headers
from starlette.middleware.gzip import GZipMiddleware
from starlette.requests import Request
from starlette.responses import Response
from starlette.types import ASGIApp, Receive, Scope, Send

from workbench.actor import resolve_optional_actor
from workbench.config import WorkbenchSettings

_SSE_EXCLUDED_CONTENT_TYPES: tuple[str, ...] = (
    "application/grpc",
    "application/gzip",
    "application/x-gzip",
    "application/zip",
    "audio/*",
    "font/woff",
    "font/woff2",
    "image/avif",
    "image/gif",
    "image/jpeg",
    "image/png",
    "image/webp",
    "text/event-stream",
    "video/*",
)

_ANON_STATIC_PATHS: frozenset[str] = frozenset(
    {"/", "/index.html", "/favicon.svg", "/logo.svg"}
)
_ANON_API_PATHS: frozenset[str] = frozenset(
    {
        "/api/v1/health",
        "/api/v1/auth/me",
        "/api/v1/auth/login",
        "/api/v1/auth/logout",
        "/api/v1/auth/register",
    }
)
_DOCS_PATHS: frozenset[str] = frozenset({"/docs", "/redoc", "/openapi.json"})


def _is_sse_request(scope: Scope) -> bool:
    path = (scope.get("path") or "").rstrip("/")
    if path.endswith("/stream") or path.endswith("/agent/chat"):
        return True
    accept = Headers(scope=scope).get("accept", "").lower()
    return "text/event-stream" in accept


class SSEAwareGZipMiddleware:
    """Wrap Starlette GZipMiddleware while guaranteeing zero buffering on SSE streams."""

    def __init__(self, app: ASGIApp, minimum_size: int = 500) -> None:
        self.app = app
        params = inspect.signature(GZipMiddleware.__init__).parameters
        if "exclude_content_types" in params:
            self._gzip: ASGIApp = GZipMiddleware(
                app,
                minimum_size=minimum_size,
                exclude_content_types=_SSE_EXCLUDED_CONTENT_TYPES,
            )
        else:
            self._gzip = GZipMiddleware(app, minimum_size=minimum_size)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or _is_sse_request(scope):
            await self.app(scope, receive, send)
            return
        await self._gzip(scope, receive, send)


class AuthBoundaryMiddleware:
    """Defense-in-depth auth gate enforcing a strict anonymous allowlist when auth_enabled=True."""

    def __init__(
        self,
        app: ASGIApp,
        settings_provider: Callable[[], WorkbenchSettings],
    ) -> None:
        self.app = app
        self._settings_provider = settings_provider

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        settings = self._settings_provider()
        if not settings.auth_enabled:
            await self.app(scope, receive, send)
            return

        method = (scope.get("method") or "GET").upper()
        if method == "OPTIONS":
            await self.app(scope, receive, send)
            return

        raw_path = scope.get("path") or "/"
        norm_path = raw_path.rstrip("/") or "/"

        if method in {"GET", "HEAD"} and (
            norm_path in _ANON_STATIC_PATHS or raw_path.startswith("/assets/")
        ):
            await self.app(scope, receive, send)
            return

        if norm_path in _ANON_API_PATHS:
            await self.app(scope, receive, send)
            return

        request = Request(scope, receive=receive)
        if resolve_optional_actor(request, settings) is not None:
            await self.app(scope, receive, send)
            return

        resp = JSONResponse({"detail": "请先登录工作台"}, status_code=401)
        await resp(scope, receive, send)


class ImmutableStaticFiles(StaticFiles):
    """StaticFiles mount emitting 1-year immutable Cache-Control headers for hashed assets."""

    async def get_response(self, path: str, scope: Scope) -> Response:
        response = await super().get_response(path, scope)
        if response.status_code in (200, 304):
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        return response
