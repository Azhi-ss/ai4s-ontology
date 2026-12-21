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
    # Admin can view all with ?all=true and open Alice's session
    assert len(admin_client.get("/api/v1/agent/sessions?all=true").json()["sessions"]) == 1
    assert admin_client.get(f"/api/v1/agent/sessions/{qa_sid}").status_code == 200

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
    assert len(admin_client.get("/api/v1/extraction/sessions?all=true").json()["sessions"]) == 1

    # 6b. Extraction job cancel is owner-or-admin only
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
    assert bob_client.post(f"/api/v1/extraction/jobs/{job_id}/cancel").status_code == 403
    assert alice_client.post(f"/api/v1/extraction/jobs/{job_id}/cancel").status_code == 200

    # 6c. Admin password reset via reset_password field
    eve_id = reg_e.json()["user"]["user_id"]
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

    # 7. Admin disables Bob -> Bob's existing cookie immediately returns 401
    disable_res = admin_client.patch(
        f"/api/v1/auth/users/{bob_id}",
        json={"is_active": False},
    )
    assert disable_res.status_code == 200
    assert disable_res.json()["user"]["is_active"] is False
    assert bob_client.get("/api/v1/domains").status_code == 401

    # 8. Admin cannot disable the last active admin
    admin_id = res_admin.json()["user"]["user_id"]
    self_disable = admin_client.patch(
        f"/api/v1/auth/users/{admin_id}",
        json={"is_active": False},
    )
    assert self_disable.status_code == 400

    # 9. Alice changes own password
    pw_res = alice_client.post(
        "/api/v1/auth/password",
        json={"old_password": "AlicePassword1!", "new_password": "AliceNewPass2!"},
    )
    assert pw_res.status_code == 200
    alice_client.post("/api/v1/auth/logout")
    assert alice_client.get("/api/v1/domains").status_code == 401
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
