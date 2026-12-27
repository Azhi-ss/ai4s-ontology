"""End-to-end tests for built-in 1A team authentication, role gating, and session isolation."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from test_governance_and_qa import _setup_temp_data_repo
from workbench.config import WorkbenchSettings
from workbench.main import create_app


def _make_settings(
    tmp_path: Path,
    *,
    data_dir: Path | None = None,
    auth_enabled: bool = True,
    invite_code: str = "TEAM2026",
) -> WorkbenchSettings:
    resolved_data = data_dir or (tmp_path / "data")
    corpus_dir = tmp_path / "corpus"
    resolved_data.mkdir(parents=True, exist_ok=True)
    corpus_dir.mkdir(parents=True, exist_ok=True)
    return WorkbenchSettings(
        data_dir=resolved_data,
        corpus_dir=corpus_dir,
        auth_enabled=auth_enabled,
        auth_secret="test-secret-key-for-hmac",
        invite_code=invite_code,
        admin_username="admin",
        admin_password="AdminPassword123!",
        frontend_dist_dir=tmp_path / "no-dist",
    )


def test_auth_disabled_preserves_local_single_owner_mode(tmp_path: Path):
    settings = _make_settings(tmp_path, auth_enabled=False)
    app = create_app(settings)
    with TestClient(app) as client:
        me = client.get("/api/v1/auth/me")
        assert me.status_code == 200
        body = me.json()
        assert body["auth_enabled"] is False
        assert body["authenticated"] is True
        assert client.get("/api/v1/domains").status_code == 200


def test_team_auth_login_invite_register_roles_and_session_isolation(tmp_path: Path):
    data_dir, _actor = _setup_temp_data_repo(tmp_path)
    settings = _make_settings(tmp_path, data_dir=data_dir, auth_enabled=True, invite_code="LAB-SECRET")
    app = create_app(settings)

    # 1. Unauthenticated requests: health & auth/me allowed; protected routes return 401
    with TestClient(app) as anon:
        assert anon.get("/api/v1/health").status_code == 200
        me = anon.get("/api/v1/auth/me").json()
        assert me["auth_enabled"] is True
        assert me["authenticated"] is False
        assert me["has_users"] is True
        assert me["needs_setup"] is False
        assert me["invite_required"] is True
        assert anon.get("/api/v1/domains").status_code == 401
        assert anon.get("/api/v1/agent/sessions").status_code == 401
        assert anon.get("/api/v1/extraction/sessions").status_code == 401

        # Wrong invite code rejected
        bad_reg = anon.post(
            "/api/v1/auth/register",
            json={
                "username": "alice",
                "display_name": "张爱丽",
                "password": "AlicePassword1!",
                "invite_code": "WRONG",
            },
        )
        assert bad_reg.status_code == 403

    # 2. Admin login + config allowed
    admin_client = TestClient(app)
    res_admin = admin_client.post(
        "/api/v1/auth/login",
        json={"username": "admin", "password": "AdminPassword123!"},
    )
    assert res_admin.status_code == 200
    assert res_admin.json()["user"]["role"] == "admin"
    assert "wb_session" in admin_client.cookies

    cfg_admin = admin_client.put(
        "/api/v1/agent/config",
        json={"mode": "offline"},
    )
    assert cfg_admin.status_code == 200

    # 3. Alice & Bob register with valid invite code (role=member)
    alice_client = TestClient(app)
    reg_a = alice_client.post(
        "/api/v1/auth/register",
        json={
            "username": "alice",
            "display_name": "张爱丽",
            "password": "AlicePassword1!",
            "invite_code": "LAB-SECRET",
        },
    )
    assert reg_a.status_code == 200
    assert reg_a.json()["user"]["role"] == "member"

    bob_client = TestClient(app)
    reg_b = bob_client.post(
        "/api/v1/auth/register",
        json={
            "username": "bob",
            "display_name": "李博",
            "password": "BobPassword1!",
            "invite_code": "LAB-SECRET",
        },
    )
    assert reg_b.status_code == 200
    bob_id = reg_b.json()["user"]["user_id"]

    # 4. Member role gating: cannot edit global LLM config, approve/reject releases, or list users
    assert alice_client.put("/api/v1/agent/config", json={"mode": "offline"}).status_code == 403
    assert alice_client.get("/api/v1/auth/users").status_code == 403
    assert (
        alice_client.post(
            "/api/v1/domains/lfp/drafts/nonexistent/approve-release",
            json={},
        ).status_code
        == 403
    )
    assert (
        alice_client.post(
            "/api/v1/domains/lfp/drafts/nonexistent/reject",
            json={"review_comment": "no"},
        ).status_code
        == 403
    )
    # Domain Owner governance mutations restricted to admin (GLOSSARY.md)
    assert (
        alice_client.put(
            "/api/v1/domains/lfp/maturity/recipe",
            json={"level": "L1", "source_kind": "owner_confirmed", "evidence_refs": ["ref1"]},
        ).status_code
        == 403
    )
    assert (
        alice_client.post(
            "/api/v1/domains/lfp/gaps",
            json={"stage": "recipe", "summary": "member should not register owner gap"},
        ).status_code
        == 403
    )
    assert (
        alice_client.patch(
            "/api/v1/domains/lfp/gaps/gap:fake",
            json={"confirmation_state": "confirmed"},
        ).status_code
        == 403
    )
    assert (
        alice_client.patch(
            "/api/v1/domains/lfp/proposals/prop-fake",
            json={"status": "rejected"},
        ).status_code
        == 403
    )

    # 5. QA session ownership isolation (including display_name spoofing regression test!)
    qa_a = alice_client.post(
        "/api/v1/agent/sessions",
        json={"scopes": [{"domain_id": "lfp", "module_id": "M2"}], "title": "Alice QA"},
    )
    assert qa_a.status_code == 201
    qa_sid = qa_a.json()["session"]["session_id"]
    assert qa_a.json()["session"]["created_by"] == "alice"

    # Eve sets display_name == "alice" (spoofing Alice's username) -> must still be isolated!
    eve_client = TestClient(app)
    reg_e = eve_client.post(
        "/api/v1/auth/register",
        json={
            "username": "eve",
            "display_name": "alice",
            "password": "EvePassword1!",
            "invite_code": "LAB-SECRET",
        },
    )
    assert reg_e.status_code == 200
    assert len(eve_client.get("/api/v1/agent/sessions").json()["sessions"]) == 0
    assert eve_client.get(f"/api/v1/agent/sessions/{qa_sid}").status_code == 403
    assert eve_client.delete(f"/api/v1/agent/sessions/{qa_sid}").status_code == 403

    assert len(alice_client.get("/api/v1/agent/sessions").json()["sessions"]) == 1
    assert len(bob_client.get("/api/v1/agent/sessions").json()["sessions"]) == 0
    assert bob_client.get(f"/api/v1/agent/sessions/{qa_sid}").status_code == 403
    assert bob_client.post(f"/api/v1/agent/sessions/{qa_sid}/cancel").status_code == 403
    assert bob_client.delete(f"/api/v1/agent/sessions/{qa_sid}").status_code == 403
    assert alice_client.post(f"/api/v1/agent/sessions/{qa_sid}/cancel").status_code == 200
    # SA-23 strict per-account isolation: even admins only see & manage their own private QA sessions
    assert len(admin_client.get("/api/v1/agent/sessions").json()["sessions"]) == 0
    assert len(admin_client.get("/api/v1/agent/sessions?all=true").json()["sessions"]) == 0
    assert admin_client.get(f"/api/v1/agent/sessions/{qa_sid}").status_code == 403
    assert admin_client.delete(f"/api/v1/agent/sessions/{qa_sid}").status_code == 403

    # 6. Extraction session ownership isolation (created_by uses unique owner_key; display_name spoofing blocked)
    ext_a = alice_client.post(
        "/api/v1/extraction/sessions",
        json={
            "mode": "incremental",
            "domain_id": "lfp",
            "target_module_id": "M2",
            "title": "Alice Build",
        },
    )
    assert ext_a.status_code == 201
    ext_sid = ext_a.json()["session"]["session_id"]
    assert ext_a.json()["session"]["created_by"] == "alice"
    assert len(alice_client.get("/api/v1/extraction/sessions").json()["sessions"]) == 1
    assert len(bob_client.get("/api/v1/extraction/sessions").json()["sessions"]) == 0
    assert len(eve_client.get("/api/v1/extraction/sessions").json()["sessions"]) == 0
    assert bob_client.get(f"/api/v1/extraction/sessions/{ext_sid}").status_code == 403
    assert eve_client.get(f"/api/v1/extraction/sessions/{ext_sid}").status_code == 403
    assert bob_client.delete(f"/api/v1/extraction/sessions/{ext_sid}").status_code == 403
    # SA-23: admin cannot view or delete another account's private extraction session
    assert len(admin_client.get("/api/v1/extraction/sessions").json()["sessions"]) == 0
    assert len(admin_client.get("/api/v1/extraction/sessions?all=true").json()["sessions"]) == 0
    assert admin_client.get(f"/api/v1/extraction/sessions/{ext_sid}").status_code == 403
    assert admin_client.delete(f"/api/v1/extraction/sessions/{ext_sid}").status_code == 403

    # 6b. Extraction job GET list/detail and cancel are owner-or-admin only
    job_a = alice_client.post(
        "/api/v1/extraction/jobs",
        json={
            "mode": "incremental",
            "domain_id": "lfp",
            "topic": "carbon coating",
            "stub_mode": True,
            "stub_delay_ms": 2000,
        },
    )
    assert job_a.status_code == 201
    job_id = job_a.json()["job_id"]
    assert len(alice_client.get("/api/v1/extraction/jobs").json()["jobs"]) == 1
    assert len(bob_client.get("/api/v1/extraction/jobs").json()["jobs"]) == 0
    assert len(admin_client.get("/api/v1/extraction/jobs?all=true").json()["jobs"]) == 1
    assert bob_client.get(f"/api/v1/extraction/jobs/{job_id}").status_code == 403
    assert alice_client.get(f"/api/v1/extraction/jobs/{job_id}").status_code == 200
    assert admin_client.get(f"/api/v1/extraction/jobs/{job_id}").status_code == 200
    assert bob_client.post(f"/api/v1/extraction/jobs/{job_id}/cancel").status_code == 403
    assert alice_client.post(f"/api/v1/extraction/jobs/{job_id}/cancel").status_code == 200

    # 6c. Admin password reset & role change immediately revoke old cookies via token_version
    eve_id = reg_e.json()["user"]["user_id"]
    eve_old_cookie = eve_client.cookies["wb_session"]
    assert eve_client.get("/api/v1/domains").status_code == 200
    role_res = admin_client.patch(f"/api/v1/auth/users/{eve_id}", json={"role": "admin"})
    assert role_res.status_code == 200
    assert (
        TestClient(app, cookies={"wb_session": eve_old_cookie})
        .get("/api/v1/domains")
        .status_code
        == 401
    )
    # Demote Eve back to member and reset password
    assert admin_client.patch(f"/api/v1/auth/users/{eve_id}", json={"role": "member"}).status_code == 200
    reset_res = admin_client.patch(
        f"/api/v1/auth/users/{eve_id}",
        json={"reset_password": "EveResetPass9!"},
    )
    assert reset_res.status_code == 200
    assert (
        TestClient(app)
        .post("/api/v1/auth/login", json={"username": "eve", "password": "EveResetPass9!"})
        .status_code
        == 200
    )

    # 7. Admin disables Bob -> Bob's existing cookie immediately returns 401 (even if later re-enabled!)
    bob_old_cookie = bob_client.cookies["wb_session"]
    disable_res = admin_client.patch(
        f"/api/v1/auth/users/{bob_id}",
        json={"is_active": False},
    )
    assert disable_res.status_code == 200
    assert disable_res.json()["user"]["is_active"] is False
    assert bob_client.get("/api/v1/domains").status_code == 401
    assert admin_client.patch(f"/api/v1/auth/users/{bob_id}", json={"is_active": True}).status_code == 200
    assert (
        TestClient(app, cookies={"wb_session": bob_old_cookie})
        .get("/api/v1/domains")
        .status_code
        == 401
    )

    # 8. Admin cannot disable the last active admin
    admin_id = res_admin.json()["user"]["user_id"]
    self_disable = admin_client.patch(
        f"/api/v1/auth/users/{admin_id}",
        json={"is_active": False},
    )
    assert self_disable.status_code == 400

    # 9. Alice changes own password -> pre-change cookie revoked immediately; logout also revokes cookie!
    alice_pre_pw_cookie = alice_client.cookies["wb_session"]
    pw_res = alice_client.post(
        "/api/v1/auth/password",
        json={"old_password": "AlicePassword1!", "new_password": "AliceNewPass2!"},
    )
    assert pw_res.status_code == 200
    assert (
        TestClient(app, cookies={"wb_session": alice_pre_pw_cookie})
        .get("/api/v1/domains")
        .status_code
        == 401
    )
    alice_post_pw_cookie = alice_client.cookies["wb_session"]
    assert alice_client.get("/api/v1/domains").status_code == 200
    alice_client.post("/api/v1/auth/logout")
    assert alice_client.get("/api/v1/domains").status_code == 401
    # Replaying the captured cookie after logout must ALSO return 401 (server-side token_version bump)
    assert (
        TestClient(app, cookies={"wb_session": alice_post_pw_cookie})
        .get("/api/v1/domains")
        .status_code
        == 401
    )
    assert (
        alice_client.post(
            "/api/v1/auth/login",
            json={"username": "alice", "password": "AlicePassword1!"},
        ).status_code
        == 401
    )
    assert (
        alice_client.post(
            "/api/v1/auth/login",
            json={"username": "alice", "password": "AliceNewPass2!"},
        ).status_code
        == 200
    )


def test_auth_login_and_register_rate_limiting(tmp_path: Path):
    from workbench.api.auth_routes import reset_auth_rate_limiter

    data_dir, _actor = _setup_temp_data_repo(tmp_path)
    settings = _make_settings(tmp_path, data_dir=data_dir, auth_enabled=True, invite_code="RATE-INV")
    app = create_app(settings)
    client = TestClient(app)

    # Exceed login threshold (10 attempts / 60s) -> 11th returns 429 with Retry-After
    for _ in range(10):
        res = client.post(
            "/api/v1/auth/login",
            json={"username": "admin", "password": "WrongPassword!"},
        )
        assert res.status_code == 401
    throttled_login = client.post(
        "/api/v1/auth/login",
        json={"username": "admin", "password": "AdminPassword123!"},
    )
    assert throttled_login.status_code == 429
    assert "retry-after" in {k.lower() for k in throttled_login.headers}

    # Exceed register threshold (10 attempts / 60s) -> 11th returns 429
    for idx in range(10):
        res = client.post(
            "/api/v1/auth/register",
            json={
                "username": f"spammer{idx}",
                "display_name": "Spam",
                "password": "SpamPassword1!",
                "invite_code": "WRONG-CODE",
            },
        )
        assert res.status_code == 403
    throttled_reg = client.post(
        "/api/v1/auth/register",
        json={
            "username": "legituser",
            "display_name": "Legit",
            "password": "LegitPassword1!",
            "invite_code": "RATE-INV",
        },
    )
    assert throttled_reg.status_code == 429

    # Reset hook restores clean state
    reset_auth_rate_limiter(app)
    ok_login = client.post(
        "/api/v1/auth/login",
        json={"username": "admin", "password": "AdminPassword123!"},
    )
    assert ok_login.status_code == 200
