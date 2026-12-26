"""Regression tests for Blurt H-0003 Builder issues (OW-32 cold-start & OW-30 stop/switch)."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from test_governance_and_qa import _setup_temp_data_repo
from workbench.config import WorkbenchSettings
from workbench.governance.store import read_release_bundle
from workbench.main import create_app


def _make_client(tmp_path: Path) -> tuple[TestClient, Path, Path]:
    data_dir, _actor = _setup_temp_data_repo(tmp_path)
    corpus_dir = tmp_path / "isolated_corpus"
    corpus_dir.mkdir(parents=True, exist_ok=True)
    repo_root = Path(__file__).resolve().parents[2]
    settings = WorkbenchSettings(
        data_dir=data_dir,
        corpus_dir=corpus_dir,
        repo_root=repo_root,
        owner_name="咏欣",
        owner_email="yongxin@example.com",
    )
    return TestClient(create_app(settings)), data_dir, corpus_dir


def test_ow32_cold_start_chinese_only_auto_slug_path_safety_and_isolated_build(
    tmp_path: Path,
) -> None:
    """Verify OW-32:
    1. Cold-start session with pure Chinese name auto-generates a safe [a-z0-9_-] slug immediately;
    2. Path traversal / unsafe domain_id values are strictly rejected with HTTP 400/422;
    3. Single-module coordinate (M1-M8) is required;
    4. Cold-start search + build works from blank baseline without mutating published domains.
    """
    client, data_dir, _corpus_dir = _make_client(tmp_path)
    before_lfp = read_release_bundle(data_dir, "lfp", "1.0.0+import.13")

    # 1. Pure Chinese name -> auto slug generated immediately
    create_resp = client.post(
        "/api/v1/extraction/sessions",
        json={
            "mode": "cold_start",
            "domain_name": "钙钛矿",
            "target_module_id": "M2",
        },
    )
    assert create_resp.status_code == 201, create_resp.text
    sess = create_resp.json()["session"]
    assert sess["mode"] == "cold_start"
    assert sess["domain_id"] == "perovskite"
    assert sess["domain_name"] == "钙钛矿"
    assert sess["target_module_id"] == "M2"
    assert sess["baseline_version"] == "0.0.0"

    # Arbitrary unseen Chinese name also auto-generates a safe hash slug
    create_resp2 = client.post(
        "/api/v1/extraction/sessions",
        json={
            "mode": "cold_start",
            "domain_name": "超导量子薄膜",
            "target_module_id": "M3",
        },
    )
    assert create_resp2.status_code == 201, create_resp2.text
    sess2 = create_resp2.json()["session"]
    assert sess2["domain_id"].startswith("new_domain_")
    assert sess2["domain_name"] == "超导量子薄膜"

    # 2. Path traversal / non-[a-z0-9_-] slug rejected
    for bad_slug in ("../etc", "a/b", "UpperCase", "钙钛矿", "-bad"):
        bad_resp = client.post(
            "/api/v1/extraction/sessions",
            json={
                "mode": "cold_start",
                "domain_id": bad_slug,
                "domain_name": "非法测试",
                "target_module_id": "M2",
            },
        )
        assert bad_resp.status_code in (400, 422), (bad_slug, bad_resp.status_code, bad_resp.text)

    # 3. Missing single module rejected
    no_mod_resp = client.post(
        "/api/v1/extraction/sessions",
        json={"mode": "cold_start", "domain_name": "固态电池", "target_module_id": ""},
    )
    assert no_mod_resp.status_code == 422

    # 4. Run stub search + build on cold-start session, verify isolated draft & untouched lfp
    sid = sess["session_id"]
    t1 = client.post(
        f"/api/v1/extraction/sessions/{sid}/messages",
        json={"content": "钙钛矿退火结晶工艺优化", "stub_mode": True},
    )
    assert t1.status_code == 200, t1.text
    assert t1.json()["turn_kind"] == "paper_selection"
    cands = t1.json()["session"]["candidate_papers"]
    assert len(cands) >= 1

    t2 = client.post(
        f"/api/v1/extraction/sessions/{sid}/messages",
        json={
            "content": "确认选文并开始建本体",
            "action": "start_extraction",
            "selected_candidate_ids": [cands[0]["candidate_id"]],
            "stub_mode": True,
        },
    )
    assert t2.status_code == 200, t2.text
    sess_t2 = t2.json()["session"]
    assert sess_t2["status"] == "draft_ready"
    assert sess_t2["private_draft"] is not None
    assert sess_t2["private_draft"]["added_count"] >= 1

    after_lfp = read_release_bundle(data_dir, "lfp", "1.0.0+import.13")
    assert len(after_lfp.entity_types) == len(before_lfp.entity_types)


def test_ow30_stop_builder_session_clears_running_status_and_preserves_history(
    tmp_path: Path,
) -> None:
    """Verify OW-30:
    1. POST /api/v1/extraction/sessions/{sid}/stop cancels an in-flight turn;
    2. Status immediately returns from `extracting` to idle/stable (`stage == 'stopped'`), never stuck;
    3. User message and stop notice with progress_logs are persisted;
    4. Lock is released so a subsequent turn succeeds cleanly.
    """
    import threading
    import time

    from workbench.extraction.session_store import update_extraction_session_record

    client, data_dir, _corpus_dir = _make_client(tmp_path)
    create_resp = client.post(
        "/api/v1/extraction/sessions",
        json={"mode": "cold_start", "domain_name": "钙钛矿", "target_module_id": "M2"},
    )
    assert create_resp.status_code == 201
    sid = create_resp.json()["session"]["session_id"]

    # Launch a slow stub turn in a background thread
    turn_result: dict[str, object] = {}

    def _run_slow_turn() -> None:
        resp = client.post(
            f"/api/v1/extraction/sessions/{sid}/messages",
            json={
                "content": "我想建立一个钙钛矿工艺优化方向的本体知识库",
                "stub_mode": True,
                "stub_delay_ms": 5000,
            },
        )
        turn_result["status_code"] = resp.status_code
        turn_result["body"] = resp.json()

    worker = threading.Thread(target=_run_slow_turn, daemon=True)
    worker.start()

    # Wait until session enters `extracting` status in SQLite
    entered_extracting = False
    for _ in range(60):
        detail = client.get(f"/api/v1/extraction/sessions/{sid}").json()["session"]
        if detail["status"] == "extracting":
            entered_extracting = True
            break
        time.sleep(0.05)
    assert entered_extracting, "Expected session to enter extracting status"

    # Invoke explicit /stop endpoint
    stop_resp = client.post(f"/api/v1/extraction/sessions/{sid}/stop")
    assert stop_resp.status_code == 200, stop_resp.text
    stop_data = stop_resp.json()
    assert stop_data["stopped"] is True
    assert stop_data["was_running"] is True
    stopped_sess = stop_data["session"]
    assert stopped_sess["status"] not in ("searching", "extracting")
    assert stopped_sess["stage"] == "stopped"
    assert stopped_sess["stage_label"] == "已停止生成"

    worker.join(timeout=5.0)
    assert not worker.is_alive()

    # Verify persisted history keeps the user prompt AND the stopped assistant notice with logs
    final_sess = client.get(f"/api/v1/extraction/sessions/{sid}").json()["session"]
    assert final_sess["status"] == "idle"
    assert final_sess["stage"] == "stopped"
    msgs = final_sess["messages"]
    assert any(
        m["role"] == "user" and "钙钛矿工艺优化" in m["content"] for m in msgs
    )
    assert any(
        m["role"] == "assistant"
        and m["turn_kind"] == "system_notice"
        and "已停止生成" in m["content"]
        and len(m.get("progress_logs") or []) >= 1
        for m in msgs
    )

    # Also verify stale `extracting` status recovery when no worker is alive
    update_extraction_session_record(
        data_dir,
        sid,
        {"status": "extracting", "stage": "running_freehand", "stage_label": "沙箱建本体执行中"},
    )
    recover_resp = client.post(f"/api/v1/extraction/sessions/{sid}/stop")
    assert recover_resp.status_code == 200
    assert recover_resp.json()["session"]["status"] == "idle"
    assert recover_resp.json()["session"]["stage"] == "stopped"

    # Follow-up turn succeeds immediately (lock cleanly released)
    followup = client.post(
        f"/api/v1/extraction/sessions/{sid}/messages",
        json={"content": "继续检索钙钛矿结晶工艺论文", "stub_mode": True},
    )
    assert followup.status_code == 200, followup.text
    assert followup.json()["turn_kind"] == "paper_selection"


def test_ow32_cold_start_rejects_published_domains_and_regenerates_slug_on_rename(
    tmp_path: Path,
) -> None:
    """Verify OW-32 hardening:
    1. Cold-start explicitly passing published domain (`lfp` / `steel` / `alu`) returns 422;
    2. Renaming an unlocked cold-start session with empty `domain_id` regenerates matching slug.
    """
    client, _data_dir, _corpus_dir = _make_client(tmp_path)

    # Published domain `lfp` exists in temp repo -> must be rejected with 422
    conflict_resp = client.post(
        "/api/v1/extraction/sessions",
        json={
            "mode": "cold_start",
            "domain_id": "lfp",
            "domain_name": "覆盖测试",
            "target_module_id": "M2",
        },
    )
    assert conflict_resp.status_code == 422, conflict_resp.text

    # Unlocked cold-start rename without custom slug updates slug from perovskite -> solid_state_battery
    created = client.post(
        "/api/v1/extraction/sessions",
        json={"mode": "cold_start", "domain_name": "钙钛矿", "target_module_id": "M2"},
    )
    assert created.status_code == 201
    sid = created.json()["session"]["session_id"]
    assert created.json()["session"]["domain_id"] == "perovskite"

    patched = client.patch(
        f"/api/v1/extraction/sessions/{sid}",
        json={
            "mode": "cold_start",
            "domain_id": "",
            "domain_name": "固态电池",
            "target_module_id": "M2",
        },
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["session"]["domain_id"] == "solid_state_battery"
    assert patched.json()["session"]["domain_name"] == "固态电池"


def test_ow30_stop_endpoint_enforces_401_and_403_under_team_auth(tmp_path: Path) -> None:
    """Verify `/extraction/sessions/{sid}/stop` rejects unauthenticated (401) and non-owner (403)."""
    data_dir, _actor = _setup_temp_data_repo(tmp_path)
    corpus_dir = tmp_path / "isolated_corpus"
    corpus_dir.mkdir(parents=True, exist_ok=True)
    repo_root = Path(__file__).resolve().parents[2]
    settings = WorkbenchSettings(
        data_dir=data_dir,
        corpus_dir=corpus_dir,
        repo_root=repo_root,
        auth_enabled=True,
        auth_secret="test-stop-auth-secret",
        invite_code="STOP-INVITE",
        admin_username="admin",
        admin_password="AdminPassword123!",
        frontend_dist_dir=tmp_path / "no-dist",
    )
    app = create_app(settings)

    # Register Alice & Bob
    alice = TestClient(app)
    r_a = alice.post(
        "/api/v1/auth/register",
        json={
            "username": "alice",
            "display_name": "爱丽丝",
            "password": "AlicePassword1!",
            "invite_code": "STOP-INVITE",
        },
    )
    assert r_a.status_code == 200, r_a.text

    bob = TestClient(app)
    r_b = bob.post(
        "/api/v1/auth/register",
        json={
            "username": "bob",
            "display_name": "鲍勃",
            "password": "BobPassword123!",
            "invite_code": "STOP-INVITE",
        },
    )
    assert r_b.status_code == 200, r_b.text

    # Alice creates a session
    c_resp = alice.post(
        "/api/v1/extraction/sessions",
        json={"mode": "cold_start", "domain_name": "钙钛矿", "target_module_id": "M2"},
    )
    assert c_resp.status_code == 201, c_resp.text
    sid = c_resp.json()["session"]["session_id"]

    # Unauthenticated -> 401
    anon = TestClient(app)
    assert anon.post(f"/api/v1/extraction/sessions/{sid}/stop").status_code == 401

    # Bob (non-owner member) -> 403
    assert bob.post(f"/api/v1/extraction/sessions/{sid}/stop").status_code == 403

    # Alice (owner) -> 200
    ok_resp = alice.post(f"/api/v1/extraction/sessions/{sid}/stop")
    assert ok_resp.status_code == 200
    assert ok_resp.json()["stopped"] is True


def test_ow30_in_flight_agent_submit_cancel_calls_interrupted_and_blocks_post_overwrite(
    tmp_path: Path, monkeypatch: object
) -> None:
    """Verify P1 fixes:
    1. `agent.submit` receives `clear_cancel=False`;
    2. Stopping mid-`submit` invokes `agent.interrupted()` leaving FreeHand `meta.json` status `idle` (not `running`);
    3. Cancellation arriving right after `submit()` returns prevents post-processing from overwriting `stopped`.
    """
    import json
    import threading
    import time

    from workbench.extraction.job_manager import extraction_job_manager
    from workbench.extraction.session_store import get_extraction_session_dirs
    from workbench.qa_engine.freehand_runtime import agent as fh_agent

    client, data_dir, _corpus_dir = _make_client(tmp_path)
    create_resp = client.post(
        "/api/v1/extraction/sessions",
        json={"mode": "cold_start", "domain_name": "钙钛矿", "target_module_id": "M2"},
    )
    assert create_resp.status_code == 201
    sid = create_resp.json()["session"]["session_id"]

    entered_submit = threading.Event()
    observed: dict[str, object] = {"clear_cancel": None, "interrupted_called": False}

    orig_interrupted = fh_agent.Agent.interrupted

    def _spy_interrupted(self: fh_agent.Agent) -> None:
        observed["interrupted_called"] = True
        orig_interrupted(self)

    def _blocking_submit(
        self: fh_agent.Agent,
        text: str,
        images: object = None,
        clear_cancel: bool = True,
    ) -> tuple[str, str]:
        _ = (text, images)
        observed["clear_cancel"] = clear_cancel
        observed["meta_path"] = self.state_dir / "meta.json"
        self.meta["status"] = "running"
        self.save_meta()
        entered_submit.set()
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            if self._cancel.is_set():
                raise fh_agent.Cancelled()
            time.sleep(0.02)
        return "replied", "不应写入"

    monkeypatch.setattr(fh_agent.Agent, "submit", _blocking_submit)  # type: ignore[attr-defined]
    monkeypatch.setattr(fh_agent.Agent, "interrupted", _spy_interrupted)  # type: ignore[attr-defined]

    def _run_turn() -> None:
        client.post(
            f"/api/v1/extraction/sessions/{sid}/messages",
            json={"content": "模拟 FreeHand 执行中停止", "stub_mode": True},
        )

    t = threading.Thread(target=_run_turn, daemon=True)
    t.start()
    assert entered_submit.wait(timeout=5.0), "Worker never reached agent.submit"

    stop_resp = client.post(f"/api/v1/extraction/sessions/{sid}/stop")
    assert stop_resp.status_code == 200, stop_resp.text
    assert stop_resp.json()["stopped"] is True
    t.join(timeout=5.0)
    assert not t.is_alive()

    assert observed["clear_cancel"] is False
    assert observed["interrupted_called"] is True

    # Verify FreeHand meta.json on disk is `idle`, NOT `running`
    meta_path = observed["meta_path"]
    assert isinstance(meta_path, Path) and meta_path.is_file()
    meta_on_disk = json.loads(meta_path.read_text(encoding="utf-8"))
    assert meta_on_disk["status"] == "idle"

    # Also verify cancellation right after `submit()` returns prevents post-processing overwrite
    def _cancel_on_return_submit(
        self: fh_agent.Agent,
        text: str,
        images: object = None,
        clear_cancel: bool = True,
    ) -> tuple[str, str]:
        _ = (self, text, images, clear_cancel)
        extraction_job_manager.cancel_session_turn(data_dir, sid)
        return "replied", "取消后不应落盘的讨论正文"

    monkeypatch.setattr(fh_agent.Agent, "submit", _cancel_on_return_submit)  # type: ignore[attr-defined]
    r2 = client.post(
        f"/api/v1/extraction/sessions/{sid}/messages",
        json={"content": "模拟后处理阶段取消", "stub_mode": True},
    )
    assert r2.status_code == 200
    sess2 = r2.json()["session"]
    assert sess2["stage"] == "stopped"
    assert all("取消后不应落盘的讨论正文" not in m["content"] for m in sess2["messages"])


