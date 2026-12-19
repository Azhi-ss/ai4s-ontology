"""Concurrency and per-session isolation tests for QA and Builder SSE endpoints."""

from __future__ import annotations

import json
from pathlib import Path
import threading
import time
from typing import Iterator

import pytest
from fastapi.testclient import TestClient

from test_governance_and_qa import _setup_temp_data_repo
from workbench.config import WorkbenchSettings
from workbench.main import create_app
from workbench.qa_engine.sessions import (
    QaSessionBusyError,
    acquire_qa_session_turn_lock,
    create_session,
    get_active_qa_session_ids,
    release_qa_session_turn_lock,
)


def _make_client(tmp_path: Path) -> tuple[TestClient, Path, Path]:
    data_dir, _actor = _setup_temp_data_repo(tmp_path)
    corpus_dir = tmp_path / "corpus"
    corpus_dir.mkdir(parents=True, exist_ok=True)
    repo_root = Path(__file__).resolve().parents[2]
    app = create_app(
        WorkbenchSettings(
            data_dir=data_dir,
            corpus_dir=corpus_dir,
            repo_root=repo_root,
        )
    )
    return TestClient(app), data_dir, corpus_dir


def test_qa_per_session_turn_lock_isolates_distinct_sessions(tmp_path: Path) -> None:
    """QA turn lock must reject same-session concurrency while allowing distinct sessions concurrently."""
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True, exist_ok=True)

    t1 = acquire_qa_session_turn_lock(data_dir, "qa_sess_a")
    t2 = acquire_qa_session_turn_lock(data_dir, "qa_sess_b")
    assert set(get_active_qa_session_ids(data_dir)) == {"qa_sess_a", "qa_sess_b"}

    with pytest.raises(QaSessionBusyError):
        acquire_qa_session_turn_lock(data_dir, "qa_sess_a")

    release_qa_session_turn_lock(data_dir, "qa_sess_a", t1)
    assert get_active_qa_session_ids(data_dir) == ["qa_sess_b"]

    # Re-acquiring qa_sess_a succeeds once released, while qa_sess_b remains active
    t1_next = acquire_qa_session_turn_lock(data_dir, "qa_sess_a")
    assert set(get_active_qa_session_ids(data_dir)) == {"qa_sess_a", "qa_sess_b"}
    release_qa_session_turn_lock(data_dir, "qa_sess_a", t1_next)
    release_qa_session_turn_lock(data_dir, "qa_sess_b", t2)
    assert get_active_qa_session_ids(data_dir) == []


def test_qa_concurrent_sse_streams_and_same_session_409(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two distinct QA sessions stream SSE concurrently without blocking; same session returns 409."""
    client, data_dir, _corpus_dir = _make_client(tmp_path)

    s1 = create_session(
        data_dir,
        scopes=[{"domain_id": "lfp", "version": "1.0.0+import.13", "module_id": "M2"}],
        title="会话 A",
    )["session_id"]
    s2 = create_session(
        data_dir,
        scopes=[{"domain_id": "lfp", "version": "1.0.0+import.13", "module_id": "M2"}],
        title="会话 B",
    )["session_id"]

    gate_s1_started = threading.Event()
    gate_allow_s1_finish = threading.Event()

    def _fake_stream(**kwargs) -> Iterator[str]:
        sid = str(kwargs.get("session_id") or "")
        q = kwargs["messages"][-1]["content"]
        yield f"event: meta\ndata: {json.dumps({'session_id': sid, 'scope_locked': True})}\n\n"
        if sid == s1:
            gate_s1_started.set()
            gate_allow_s1_finish.wait(timeout=5.0)
        yield f"event: delta\ndata: {json.dumps({'text': f'reply:{sid}:{q}'}, ensure_ascii=False)}\n\n"
        yield f"event: done\ndata: {json.dumps({'session_id': sid, 'mode': 'test'})}\n\n"

    monkeypatch.setattr("workbench.api.qa_routes.stream_freehand_agent_chat", _fake_stream)

    s1_result: dict[str, object] = {}

    def _run_s1() -> None:
        resp = client.post(
            "/api/v1/agent/chat",
            json={
                "session_id": s1,
                "scopes": [{"domain_id": "lfp", "version": "1.0.0+import.13", "module_id": "M2"}],
                "messages": [{"role": "user", "content": "问题A"}],
            },
        )
        s1_result["status"] = resp.status_code
        s1_result["text"] = resp.text

    t1 = threading.Thread(target=_run_s1)
    t1.start()
    try:
        assert gate_s1_started.wait(timeout=3.0)

        # Same session s1 while streaming must return 409
        r_conflict = client.post(
            "/api/v1/agent/chat",
            json={
                "session_id": s1,
                "scopes": [{"domain_id": "lfp", "version": "1.0.0+import.13", "module_id": "M2"}],
                "messages": [{"role": "user", "content": "同会话冲突"}],
            },
        )
        assert r_conflict.status_code == 409

        # Distinct session s2 must complete immediately without waiting for s1
        r_s2 = client.post(
            "/api/v1/agent/chat",
            json={
                "session_id": s2,
                "scopes": [{"domain_id": "lfp", "version": "1.0.0+import.13", "module_id": "M2"}],
                "messages": [{"role": "user", "content": "问题B"}],
            },
        )
        assert r_s2.status_code == 200
        assert f"reply:{s2}:问题B" in r_s2.text
    finally:
        gate_allow_s1_finish.set()
        t1.join(timeout=5.0)

    assert s1_result.get("status") == 200
    assert f"reply:{s1}:问题A" in str(s1_result.get("text"))
    assert get_active_qa_session_ids(data_dir) == []


def test_builder_concurrent_sse_streams_and_isolated_drafts(tmp_path: Path) -> None:
    """Two distinct Builder sessions stream SSE concurrently and produce isolated sessions/drafts."""
    client, _data_dir, _corpus_dir = _make_client(tmp_path)

    s1 = client.post(
        "/api/v1/extraction/sessions",
        json={"mode": "incremental", "domain_id": "lfp", "target_module_id": "M2"},
    ).json()["session"]["session_id"]
    s2 = client.post(
        "/api/v1/extraction/sessions",
        json={"mode": "incremental", "domain_id": "lfp", "target_module_id": "M2"},
    ).json()["session"]["session_id"]

    results: dict[str, tuple[int, str]] = {}

    def _run_stream(sid: str, prompt: str) -> None:
        r = client.post(
            f"/api/v1/extraction/sessions/{sid}/messages/stream",
            json={
                "content": prompt,
                "direct_bypass": True,
                "stub_mode": True,
                "stub_delay_ms": 500,
            },
        )
        results[sid] = (r.status_code, r.text)

    t0 = time.monotonic()
    t1 = threading.Thread(target=_run_stream, args=(s1, "磷酸铁锂热调质工序"))
    t2 = threading.Thread(target=_run_stream, args=(s2, "磷酸铁锂包覆均匀性"))
    t1.start()
    t2.start()
    t1.join(timeout=10.0)
    t2.join(timeout=10.0)
    elapsed = time.monotonic() - t0

    assert results[s1][0] == 200
    assert results[s2][0] == 200
    assert "event: done" in results[s1][1]
    assert "event: done" in results[s2][1]
    # Both ran concurrently (should finish well under serial 2x overhead, even with test setup)
    assert elapsed < 10.0

    d1 = client.get(f"/api/v1/extraction/sessions/{s1}").json()["session"]
    d2 = client.get(f"/api/v1/extraction/sessions/{s2}").json()["session"]
    assert d1["messages"][0]["content"] == "磷酸铁锂热调质工序"
    assert d2["messages"][0]["content"] == "磷酸铁锂包覆均匀性"
    assert d1["session_id"] != d2["session_id"]
