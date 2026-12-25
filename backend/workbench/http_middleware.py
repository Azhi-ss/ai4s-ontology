"""ASGI middlewares for SSE-safe GZip compression, immutable asset caching, and auth boundaries."""

from __future__ import annotations

import inspect
import zlib
from collections.abc import Callable
from urllib.parse import unquote

from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.datastructures import Headers, MutableHeaders
from starlette.middleware.gzip import GZipMiddleware
from starlette.requests import Request
from starlette.responses import Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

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
    }
)


def _is_sse_request(scope: Scope) -> bool:
    path = (scope.get("path") or "").rstrip("/")
    if path.endswith("/stream") or path.endswith("/agent/chat"):
        return True
    accept = Headers(scope=scope).get("accept", "").lower()
    return "text/event-stream" in accept


def _has_unsafe_path_segments(path_value: str) -> bool:
    """Return True if raw or percent-decoded path contains traversal (`..`) or backslashes."""
    candidates = [path_value]
    decoded_once = unquote(path_value)
    if decoded_once != path_value:
        candidates.append(decoded_once)
    decoded_twice = unquote(decoded_once)
    if decoded_twice != decoded_once:
        candidates.append(decoded_twice)

    for candidate in candidates:
        if "\\" in candidate:
            return True
        if any(seg == ".." for seg in candidate.split("/")):
            return True
    return False


def _scope_has_unsafe_path(scope: Scope) -> bool:
    path_str = scope.get("path") or "/"
    if _has_unsafe_path_segments(path_str):
        return True
    raw_bytes = scope.get("raw_path")
    if isinstance(raw_bytes, (bytes, bytearray)) and raw_bytes:
        raw_str = raw_bytes.decode("latin-1", errors="ignore")
        if _has_unsafe_path_segments(raw_str):
            return True
    return False


class _FallbackSSEAwareGZipApp:
    """Response-Content-Type-aware GZip fallback for Starlette versions without exclude_content_types."""

    def __init__(self, app: ASGIApp, minimum_size: int = 500) -> None:
        self.app = app
        self.minimum_size = minimum_size

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or "gzip" not in Headers(scope=scope).get("accept-encoding", "").lower():
            await self.app(scope, receive, send)
            return

        initial_message: Message = {}
        bypass = False
        started = False
        compressor: zlib._Compress | None = None

        async def _send_wrapper(message: Message) -> None:
            nonlocal initial_message, bypass, started, compressor
            msg_type = message["type"]
            if msg_type == "http.response.start":
                initial_message = message
                headers = Headers(raw=message.get("headers", []))
                media_type = headers.get("content-type", "").partition(";")[0].strip().lower()
                bypass = (
                    media_type == "text/event-stream"
                    or "content-encoding" in headers
                    or message.get("status") == 206
                )
                if bypass:
                    await send(message)
                return

            if msg_type != "http.response.body":
                await send(message)
                return

            if bypass:
                await send(message)
                return

            body = message.get("body", b"")
            more_body = bool(message.get("more_body", False))

            if not started:
                started = True
                if not more_body and len(body) < self.minimum_size:
                    await send(initial_message)
                    await send(message)
                    return

                compressor = zlib.compressobj(6, zlib.DEFLATED, 16 + zlib.MAX_WBITS)
                compressed = (
                    compressor.compress(body) + compressor.flush(zlib.Z_SYNC_FLUSH)
                    if more_body
                    else compressor.compress(body) + compressor.flush()
                )
                headers = MutableHeaders(raw=initial_message.setdefault("headers", []))
                headers.add_vary_header("Accept-Encoding")
                headers["Content-Encoding"] = "gzip"
                if more_body:
                    if "content-length" in headers:
                        del headers["content-length"]
                else:
                    headers["Content-Length"] = str(len(compressed))
                message = {**message, "body": compressed}
                await send(initial_message)
                await send(message)
                return

            assert compressor is not None
            compressed = (
                compressor.compress(body) + compressor.flush(zlib.Z_SYNC_FLUSH)
                if more_body
                else compressor.compress(body) + compressor.flush()
            )
            await send({**message, "body": compressed})

        await self.app(scope, receive, _send_wrapper)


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
            self._gzip = _FallbackSSEAwareGZipApp(app, minimum_size=minimum_size)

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
        unsafe_path = _scope_has_unsafe_path(scope)

        if not unsafe_path and method in {"GET", "HEAD"} and (
            norm_path in _ANON_STATIC_PATHS or raw_path.startswith("/assets/")
        ):
            await self.app(scope, receive, send)
            return

        if not unsafe_path and norm_path in _ANON_API_PATHS:
            await self.app(scope, receive, send)
            return

        if (
            not unsafe_path
            and norm_path == "/api/v1/auth/register"
            and bool(settings.invite_code.strip())
        ):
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
