"""Regression tests for P1-1 QA pre-registration window and permanent deletion tombstone."""

from __future__ import annotations

from pathlib import Path
import threading

from fastapi.testclient import TestClient
import pytest

from test_governance_and_qa import _setup_temp_data_repo
from workbench.config import WorkbenchSettings
from workbench.main import create_app
from workbench.qa_engine.freehand_adapter import stream_freehand_agent_chat
from workbench.qa_engine.llm_config import resolve_runtime_llm
from workbench.qa_engine.qa_cancel_registry import (
    is_qa_session_deleted,
    preregister_active_qa_turn,
    register_active_qa_turn,
    unregister_active_qa_turn,
)
from workbench.qa_engine.sessions import (
    QaSessionDeletedError,
    create_session,
    get_session_dir,
    save_session_turn,
)


def _make_local_settings(tmp_path: Path, data_dir: Path) -> WorkbenchSettings:
    corpus_dir = tmp_path / "corpus"
    corpus_dir.mkdir(parents=True, exist_ok=True)
    return WorkbenchSettings(
        data_dir=data_dir,
        corpus_dir=corpus_dir,
        auth_enabled=False,
        frontend_dist_dir=tmp_path / "no-dist",
    )


def test_p1_1_deleted_session_tombstone_never_cleared_by_create_or_stream(tmp_path: Path):
    """After DELETE, create_session / register / stream_freehand_agent_chat / POST chat must NOT clear tombstone or write meta.json."""
    data_dir, _actor = _setup_temp_data_repo(tmp_path)
    settings = _make_local_settings(tmp_path, data_dir)
    app = create_app(settings)
    client = TestClient(app)

    sid = client.post(
        "/api/v1/agent/sessions",
        json={"scopes": [{"domain_id": "lfp", "module_id": "M2"}], "title": "一次性会话"},
    ).json()["session"]["session_id"]
    sdir = get_session_dir(data_dir, sid)
    assert (sdir / "meta.json").is_file()

    # Delete marks permanent tombstone and purges disk directory
    assert client.delete(f"/api/v1/agent/sessions/{sid}").status_code == 200
    assert is_qa_session_deleted(data_dir, sid) is True
    assert not sdir.exists()

    # 1. Direct create_session with deleted sid fails closed, keeps tombstone, creates zero files
    with pytest.raises(QaSessionDeletedError):
        create_session(
            data_dir,
            scopes=[{"domain_id": "lfp", "version": "1.0.0", "module_id": "M2"}],
            session_id=sid,
        )
    assert is_qa_session_deleted(data_dir, sid) is True
    assert not sdir.exists()
    assert not (sdir / "meta.json").exists()

    # 2. Direct preregister / register fail closed
    with pytest.raises(QaSessionDeletedError):
        preregister_active_qa_turn(data_dir, sid)
    with pytest.raises(QaSessionDeletedError):
        register_active_qa_turn(data_dir, sid, threading.Event())

    # 3. Direct stream_freehand_agent_chat aborts cleanly without writing meta.json
    runtime_llm = resolve_runtime_llm(data_dir, force_offline=True)
    frames = list(
        stream_freehand_agent_chat(
            data_dir=data_dir,
            repo_root=settings.repo_root,
            corpus_dir=settings.corpus_dir,
            scopes=[{"domain_id": "lfp", "display_name": "磷酸铁锂", "version": "1.0.0", "module_id": "M2"}],
            messages=[{"role": "user", "content": "复活测试"}],
            runtime_llm=runtime_llm,
            session_id=sid,
            web_search_enabled=False,
        )
    )
    assert any('"mode": "deleted"' in f for f in frames)
    assert is_qa_session_deleted(data_dir, sid) is True
    assert not sdir.exists()
    assert not (sdir / "meta.json").exists()

    # 4. HTTP POST /api/v1/agent/chat targeting deleted sid returns 404 and leaves zero disk artifacts
    chat_res = client.post(
        "/api/v1/agent/chat",
        json={
            "session_id": sid,
            "scopes": [{"domain_id": "lfp", "module_id": "M2"}],
            "messages": [{"role": "user", "content": "迟到的请求"}],
        },
    )
    assert chat_res.status_code == 404
    assert is_qa_session_deleted(data_dir, sid) is True
    assert not sdir.exists()
    assert not (sdir / "meta.json").exists()


def test_p1_1_preregister_window_waits_for_exit_and_blocks_meta_resurrection(tmp_path: Path):
    """DELETE arriving after pre-registration but before create_session cancels the slot, waits for exit, and leaves zero files."""
    data_dir, _actor = _setup_temp_data_repo(tmp_path)
    settings = _make_local_settings(tmp_path, data_dir)
    app = create_app(settings)
    client = TestClient(app)

    sid = client.post(
        "/api/v1/agent/sessions",
        json={"scopes": [{"domain_id": "lfp", "module_id": "M2"}], "title": "预注册窗口测试"},
    ).json()["session"]["session_id"]
    sdir = get_session_dir(data_dir, sid)

    preregistered = threading.Event()
    create_blocked = threading.Event()
    save_returned: list[dict] = []

    def _simulate_preregistered_turn() -> None:
        ev = preregister_active_qa_turn(data_dir, sid)
        preregistered.set()
        try:
            # Wait until DELETE sets our pre-registered cancel event
            assert ev.wait(timeout=3.0)
            # Attempting create_session inside this window must raise QaSessionDeletedError
            with pytest.raises(QaSessionDeletedError):
                create_session(
                    data_dir,
                    scopes=[{"domain_id": "lfp", "version": "1.0.0", "module_id": "M2"}],
                    session_id=sid,
                )
            create_blocked.set()
            save_returned.append(
                save_session_turn(
                    data_dir,
                    sid,
                    user_text="hi",
                    assistant_record={"id": "a1", "content": "late"},
                    context_used_pct=1.0,
                )
            )
        finally:
            unregister_active_qa_turn(data_dir, sid, ev)

    t = threading.Thread(target=_simulate_preregistered_turn, daemon=True)
    t.start()
    assert preregistered.wait(timeout=3.0)

    del_res = client.delete(f"/api/v1/agent/sessions/{sid}")
    assert del_res.status_code == 200
    t.join(timeout=3.0)
    assert not t.is_alive()
    assert create_blocked.is_set()
    assert save_returned == [{}]
    assert is_qa_session_deleted(data_dir, sid) is True
    assert not sdir.exists()
    assert not (sdir / "meta.json").exists()
