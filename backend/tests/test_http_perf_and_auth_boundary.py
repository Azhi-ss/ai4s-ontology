"""Tests for GZip compression (SSE-safe), static Cache-Control headers, and strict auth boundaries."""

from __future__ import annotations

import asyncio
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import StreamingResponse
from fastapi.testclient import TestClient

from test_governance_and_qa import _setup_temp_data_repo
from workbench.config import WorkbenchSettings
from workbench.http_middleware import SSEAwareGZipMiddleware, _FallbackSSEAwareGZipApp
from workbench.main import create_app


def _make_fake_dist(tmp_path: Path) -> Path:
    dist_dir = tmp_path / "dist"
    assets_dir = dist_dir / "assets"
    assets_dir.mkdir(parents=True, exist_ok=True)
    (dist_dir / "index.html").write_text(
        "<!doctype html><html><body><div id='root'></div></body></html>",
        encoding="utf-8",
    )
    (dist_dir / "favicon.svg").write_text("<svg xmlns='http://www.w3.org/2000/svg'></svg>", encoding="utf-8")
    (dist_dir / "logo.svg").write_text("<svg xmlns='http://www.w3.org/2000/svg'></svg>", encoding="utf-8")
    (assets_dir / "index-abc12345.js").write_text(
        "console.log('" + ("A" * 2000) + "');\n",
        encoding="utf-8",
    )
    return dist_dir


def _make_settings(
    tmp_path: Path,
    *,
    data_dir: Path | None = None,
    dist_dir: Path | None = None,
    auth_enabled: bool = False,
    invite_code: str = "",
) -> WorkbenchSettings:
    resolved_data = data_dir or (tmp_path / "data")
    corpus_dir = tmp_path / "corpus"
    resolved_data.mkdir(parents=True, exist_ok=True)
    corpus_dir.mkdir(parents=True, exist_ok=True)
    return WorkbenchSettings(
        data_dir=resolved_data,
        corpus_dir=corpus_dir,
        auth_enabled=auth_enabled,
        auth_secret="perf-auth-boundary-test-secret",
        invite_code=invite_code,
        admin_username="admin",
        admin_password="AdminPassword123!",
        frontend_dist_dir=dist_dir or _make_fake_dist(tmp_path),
    )


def test_gzip_compresses_large_json_and_skips_sse_streams(tmp_path: Path):
    data_dir, _actor = _setup_temp_data_repo(tmp_path)
    settings = _make_settings(tmp_path, data_dir=data_dir, auth_enabled=False)
    app = create_app(settings)

    with TestClient(app) as client:
        # 1. Large JSON bundle must be gzip-compressed when Accept-Encoding: gzip is sent
        bundle_resp = client.get(
            "/api/v1/domains/lfp/bundle",
            headers={"Accept-Encoding": "gzip"},
        )
        assert bundle_resp.status_code == 200
        assert bundle_resp.headers.get("content-encoding") == "gzip"
        assert "bundle" in bundle_resp.json()

        # 2. Large static JS asset is also compressed when requested with gzip
        js_resp = client.get(
            "/assets/index-abc12345.js",
            headers={"Accept-Encoding": "gzip"},
        )
        assert js_resp.status_code == 200
        assert js_resp.headers.get("content-encoding") == "gzip"

        # 3. Real QA SSE endpoint (/api/v1/agent/chat) must NOT have gzip Content-Encoding
        with client.stream(
            "POST",
            "/api/v1/agent/chat",
            json={
                "scopes": [{"domain_id": "lfp", "module_id": "M2"}],
                "messages": [{"role": "user", "content": "什么是磷酸铁锂"}],
                "force_offline": True,
            },
            headers={"Accept-Encoding": "gzip"},
        ) as qa_sse:
            assert qa_sse.status_code == 200
            assert "text/event-stream" in (qa_sse.headers.get("content-type") or "")
            assert qa_sse.headers.get("content-encoding") is None

    # 4. Arbitrary non-/stream SSE path with >500B chunks is also excluded from GZip buffering
    sse_app = FastAPI()
    sse_app.add_middleware(SSEAwareGZipMiddleware, minimum_size=500)

    @sse_app.get("/custom-events")
    async def _custom_sse() -> StreamingResponse:
        async def _gen():
            yield "event: chunk\ndata: " + ("x" * 700) + "\n\n"
            await asyncio.sleep(0)
            yield "event: done\ndata: ok\n\n"

        return StreamingResponse(_gen(), media_type="text/event-stream")

    with TestClient(sse_app) as sse_client:
        with sse_client.stream(
            "GET",
            "/custom-events",
            headers={"Accept-Encoding": "gzip"},
        ) as sse_resp:
            assert sse_resp.status_code == 200
            assert "text/event-stream" in (sse_resp.headers.get("content-type") or "")
            assert sse_resp.headers.get("content-encoding") is None
            full_text = "".join(sse_resp.iter_text())
            assert "event: chunk" in full_text
            assert "event: done" in full_text

    # 5. Legacy fallback middleware also compresses JSON and skips text/event-stream
    legacy_app = FastAPI()
    legacy_app.add_middleware(_FallbackSSEAwareGZipApp, minimum_size=500)

    @legacy_app.get("/big-json")
    async def _big_json() -> dict[str, str]:
        return {"payload": "z" * 1200}

    @legacy_app.get("/legacy-sse")
    async def _legacy_sse() -> StreamingResponse:
        async def _gen():
            yield "event: msg\ndata: " + ("y" * 700) + "\n\n"

        return StreamingResponse(_gen(), media_type="text/event-stream")

    with TestClient(legacy_app) as legacy_client:
        json_res = legacy_client.get("/big-json", headers={"Accept-Encoding": "gzip"})
        assert json_res.status_code == 200
        assert json_res.headers.get("content-encoding") == "gzip"
        assert len(json_res.json()["payload"]) == 1200

        with legacy_client.stream(
            "GET",
            "/legacy-sse",
            headers={"Accept-Encoding": "gzip"},
        ) as legacy_sse:
            assert legacy_sse.status_code == 200
            assert legacy_sse.headers.get("content-encoding") is None
            assert "event: msg" in "".join(legacy_sse.iter_text())


def test_static_assets_and_spa_html_cache_control_headers(tmp_path: Path):
    settings = _make_settings(tmp_path, auth_enabled=False)
    app = create_app(settings)

    with TestClient(app) as client:
        # Hashed Vite assets: 1-year immutable cache
        asset_resp = client.get("/assets/index-abc12345.js")
        assert asset_resp.status_code == 200
        assert asset_resp.headers.get("cache-control") == "public, max-age=31536000, immutable"

        # SPA HTML entrypoints: always revalidate (no-cache) for both GET and HEAD
        for html_path in ("/", "/index.html", "/some/client/route"):
            resp = client.get(html_path)
            assert resp.status_code == 200, html_path
            assert resp.headers.get("cache-control") == "no-cache", html_path

        head_root = client.head("/")
        assert head_root.status_code == 200
        assert head_root.headers.get("cache-control") == "no-cache"

        # Static brand icons: 1-day public cache
        for icon_path in ("/favicon.svg", "/logo.svg"):
            resp = client.get(icon_path)
            assert resp.status_code == 200, icon_path
            assert resp.headers.get("cache-control") == "public, max-age=86400", icon_path


def test_auth_enabled_strict_single_layer_security_boundary(tmp_path: Path):
    data_dir, _actor = _setup_temp_data_repo(tmp_path)
    settings = _make_settings(
        tmp_path,
        data_dir=data_dir,
        auth_enabled=True,
        invite_code="",  # No self-registration allowed when invite_code is empty
    )
    app = create_app(settings)

    with TestClient(app) as anon:
        # 1. Anonymous allowlist: static shell/assets (GET & HEAD), minimal health probe, auth/me & auth/logout
        assert anon.get("/").status_code == 200
        assert anon.get("/").headers.get("cache-control") == "no-cache"
        head_resp = anon.head("/")
        assert head_resp.status_code == 200
        assert head_resp.headers.get("cache-control") == "no-cache"
        assert anon.get("/favicon.svg").status_code == 200
        assert anon.get("/logo.svg").status_code == 200
        asset_resp = anon.get("/assets/index-abc12345.js")
        assert asset_resp.status_code == 200
        assert asset_resp.headers.get("cache-control") == "public, max-age=31536000, immutable"

        # Path traversal or backslash attempts under /assets/ must be rejected with 401 by AuthBoundaryMiddleware
        for traversal_path in (
            "/assets/%2e%2e/api/v1/domains",
            "/assets/%2e%2e%2fapi/v1/domains",
            "/assets/..%5cindex.html",
            "/assets/foo\\bar",
        ):
            trav_resp = anon.get(traversal_path)
            assert trav_resp.status_code == 401, f"Expected 401 for {traversal_path}, got {trav_resp.status_code}"

        health_resp = anon.get("/api/v1/health")
        assert health_resp.status_code == 200
        assert health_resp.json() == {"status": "ok", "auth_enabled": True}

        me_resp = anon.get("/api/v1/auth/me")
        assert me_resp.status_code == 200
        assert me_resp.json()["auth_enabled"] is True
        assert me_resp.json()["authenticated"] is False
        assert me_resp.json()["user"] is None

        # Self-registration must be blocked at the auth boundary (401) when WORKBENCH_INVITE_CODE is unset
        reg_resp = anon.post(
            "/api/v1/auth/register",
            json={
                "username": "intruder",
                "display_name": "Intruder",
                "password": "Password123!",
                "invite_code": "",
            },
        )
        assert reg_resp.status_code == 401

        # 2. FastAPI OpenAPI / Swagger / ReDoc must NEVER be exposed anonymously
        for doc_path in ("/docs", "/docs/oauth2-redirect", "/redoc", "/openapi.json"):
            doc_resp = anon.get(doc_path)
            assert doc_resp.status_code == 401, f"Expected 401 for {doc_path}, got {doc_resp.status_code}"

        # 3. Every business, corpus, governance, extraction, QA & admin API route must return 401
        protected_get_paths = [
            "/api/v1/context",
            "/api/v1/domains",
            "/api/v1/panorama/coverage",
            "/api/v1/domains/lfp/bundle",
            "/api/v1/domains/lfp/domain-rules",
            "/api/v1/domains/lfp/releases",
            "/api/v1/domains/lfp/gaps",
            "/api/v1/domains/lfp/proposals",
            "/api/v1/domains/lfp/drafts",
            "/api/v1/domains/lfp/export-html",
            "/api/v1/domains/lfp/literature",
            "/api/v1/domains/lfp/literature/S001",
            "/api/v1/domains/lfp/literature/S001/pdf",
            "/api/v1/agent/config",
            "/api/v1/agent/sessions",
            "/api/v1/extraction/sessions",
            "/api/v1/extraction/jobs",
            "/api/v1/auth/users",
            "/api/v1/nonexistent-endpoint",
        ]
        for path in protected_get_paths:
            resp = anon.get(path)
            assert resp.status_code == 401, f"Expected 401 for GET {path}, got {resp.status_code}"

        # Protected POST/PUT endpoints also return 401 when unauthenticated
        assert anon.post("/api/v1/agent/chat", json={"domain_id": "lfp", "question": "hi"}).status_code == 401
        assert anon.put("/api/v1/agent/config", json={"mode": "offline"}).status_code == 401
        assert anon.post("/api/v1/auth/password", json={"old_password": "a", "new_password": "b123456"}).status_code == 401

        # 4. Authenticated admin can access business APIs, while OpenAPI docs stay disabled (404, never SPA HTML)
        login_resp = anon.post(
            "/api/v1/auth/login",
            json={"username": "admin", "password": "AdminPassword123!"},
        )
        assert login_resp.status_code == 200
        ctx_resp = anon.get("/api/v1/context")
        assert ctx_resp.status_code == 200
        lfp_ctx = next(d for d in ctx_resp.json()["domains"] if d["id"] == "lfp")
        assert isinstance(lfp_ctx["pending_release_count"], int)
        initial_pending = lfp_ctx["pending_release_count"]

        # Creating a proposal increments lightweight pending_release_count in /api/v1/context
        prop_res = anon.post(
            "/api/v1/domains/lfp/proposals",
            json={
                "title": "校验顶栏轻量待审计数",
                "rationale": "context 轻量计数验证",
                "proposed_change": {},
            },
        )
        assert prop_res.status_code == 201
        ctx_after = anon.get("/api/v1/context")
        lfp_after = next(d for d in ctx_after.json()["domains"] if d["id"] == "lfp")
        assert lfp_after["pending_release_count"] == initial_pending + 1

        assert anon.get("/api/v1/domains/lfp/bundle").status_code == 200
        for doc_path in ("/docs", "/redoc", "/openapi.json"):
            doc_resp = anon.get(doc_path)
            assert doc_resp.status_code == 404, f"Expected 404 for authenticated {doc_path}, got {doc_resp.status_code}"
