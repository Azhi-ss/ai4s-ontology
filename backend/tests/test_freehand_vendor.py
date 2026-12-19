"""Comprehensive tests for vendored microsoft/FreeHand runtime, OS sandbox hardening, and SSE adapter."""

from __future__ import annotations

import json
import os
import platform
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from workbench.config import WorkbenchSettings
from workbench.main import create_app
from workbench.qa_engine.freehand_adapter import (
    VENDORED_PROMPT_PATH,
    build_domain_context_block,
    prepare_freehand_agent,
    stream_freehand_agent_chat,
)
from workbench.qa_engine.freehand_runtime import agent as fh_agent
from workbench.qa_engine.freehand_runtime import calltrace as fh_trace
from workbench.qa_engine.freehand_runtime import providers as fh_providers
from workbench.qa_engine.llm_config import RuntimeLlmConfig
from workbench.qa_engine.sandbox import (
    SandboxStatus,
    build_strict_docker_argv,
    detect_sandbox_status,
    make_freehand_bash_wrapper,
)
from workbench.qa_engine.sessions import create_session, delete_session, get_session_dir, get_session_trace_dir

from test_governance_and_qa import _setup_temp_data_repo


def _parse_sse(raw: str) -> list[tuple[str, dict[str, Any]]]:
    events: list[tuple[str, dict[str, Any]]] = []
    for block in raw.strip().split("\n\n"):
        if not block.strip():
            continue
        ev_type = "message"
        data_lines: list[str] = []
        for line in block.splitlines():
            if line.startswith("event:"):
                ev_type = line[6:].strip()
            elif line.startswith("data:"):
                data_lines.append(line[5:].strip())
        if data_lines:
            events.append((ev_type, json.loads("\n".join(data_lines))))
    return events


class _ScriptedChatProvider(fh_providers.Chat):
    """Scripted provider matching FreeHand's test style (records requests into calltrace & returns scripted turns)."""

    def __init__(self, turns: list[Any]) -> None:
        self._turns = list(turns)
        self.sent_bodies: list[dict[str, Any]] = []
        self.received_tokens: list[tuple[str | None, str]] = []

    def send(self, agent: Any, token: str | None, kind: str) -> dict[str, Any]:
        body = self.body(agent)
        agent.sending(body, "messages")
        self.sent_bodies.append(body)
        self.received_tokens.append((token, kind))
        idx = len(self.sent_bodies) - 1
        step = self._turns[idx]
        if callable(step):
            resp = step(agent, body)
        else:
            resp = step
        content = (resp.get("output") or {}).get("content")
        if isinstance(content, str) and content and not (resp.get("output") or {}).get("tool_calls"):
            agent._on_stream("response.output_text.delta", {"delta": content})
            agent._on_stream("response.output_item.done", {})
            agent._on_stream("response.completed", {})
        return resp


def _chat_resp(
    *,
    content: str = "",
    tool_calls: list[dict[str, Any]] | None = None,
    input_tokens: int = 500,
    cached_tokens: int = 0,
    output_tokens: int = 60,
) -> dict[str, Any]:
    msg: dict[str, Any] = {"role": "assistant", "content": content}
    if tool_calls:
        msg["tool_calls"] = tool_calls
    return {
        "output": msg,
        "usage": {
            "input_tokens": input_tokens,
            "input_tokens_details": {"cached_tokens": cached_tokens, "cache_write_tokens": 0},
            "output_tokens": output_tokens,
            "output_tokens_details": {"reasoning_tokens": 0},
        },
        "model": "deepseek-v4.1-flash",
        "status": "completed",
        "refusal": None,
        "incomplete_details": None,
    }


def _bash_call(call_id: str, command: str, description: str) -> dict[str, Any]:
    return {
        "id": call_id,
        "type": "function",
        "function": {
            "name": "bash",
            "arguments": json.dumps({"command": command, "description": description}, ensure_ascii=False),
        },
    }


def test_vendored_prompt_tool_specs_and_context_block() -> None:
    runtime_dir = VENDORED_PROMPT_PATH.parent
    assert (runtime_dir / "LICENSE").is_file()
    assert (runtime_dir / "VENDORED.md").is_file()
    prompt_text = VENDORED_PROMPT_PATH.read_text(encoding="utf-8")
    assert "{transcript_path}" in prompt_text
    assert "{image_part}" in prompt_text
    assert "Tool: bash." in prompt_text

    specs = fh_agent.tool_specs("tester")
    assert len(specs) == 1
    assert specs[0]["name"] == "bash"
    assert specs[0]["parameters"]["required"] == ["command", "description"]
    assert "timeout_s" in specs[0]["parameters"]["properties"]

    ctx = build_domain_context_block("lfp", "磷酸铁锂", "1.0.0+import.13")
    assert len(ctx.splitlines()) <= 35
    for needle in (
        "<context>",
        "<workspace_context>",
        "CATALOG.md",
        "$ONTOLOGY_DATA_DIR",
        "$TMPDIR",
        "qa_search.py",
        "citations.json",
        "[1]",
    ):
        assert needle in ctx

    ctx_offline = build_domain_context_block(
        "lfp", "磷酸铁锂", "1.0.0+import.13", web_search_enabled=False
    )
    assert "当前所选领域的入库文献未涉及该内容" in ctx_offline


def test_strict_sandbox_escape_prevention_via_freehand_agent(tmp_path: Path, monkeypatch) -> None:
    data_dir, _ = _setup_temp_data_repo(tmp_path)
    repo_root = Path(__file__).resolve().parents[2]
    status = detect_sandbox_status()
    if platform.system().lower() == "darwin":
        assert status.available is True
        assert status.backend == "seatbelt"
    if not status.available:
        pytest.skip("No OS sandbox available on this host")

    # Seed secrets, sibling session, sqlite, and calltrace outside current session
    sess = create_session(data_dir, domain_id="lfp", version="1.0.0+import.13")
    sid = sess["session_id"]
    sdir = get_session_dir(data_dir, sid)

    other_sess = create_session(data_dir, domain_id="lfp", version="1.0.0+import.13")
    other_dir = get_session_dir(data_dir, other_sess["session_id"])
    (other_dir / "transcript.json").write_text('{"items":[{"role":"user","content":"OTHER_SESSION_SECRET"}]}\n', encoding="utf-8")

    secret_cfg = data_dir / ".workbench" / "llm_config.json"
    secret_cfg.write_text('{"api_key":"sk-workbench-secret-999"}\n', encoding="utf-8")
    fake_sqlite = data_dir / ".workbench" / "state.sqlite3"
    if not fake_sqlite.exists():
        fake_sqlite.write_text("SQLITE_SECRET_CONTENT", encoding="utf-8")

    monkeypatch.setenv("OPENAI_API_KEY", "sk-env-leak-check-111")
    monkeypatch.setenv("ONTOLOGY_LLM_API_KEY", "sk-env-leak-check-222")

    runtime_llm = RuntimeLlmConfig(
        online=True,
        mode="custom",
        source="test",
        provider_id="test",
        base_url="http://127.0.0.1:9/v1",
        model="deepseek-v4.1-flash",
        api_key="sk-in-memory-only-333",
        context_window=128000,
    )
    agent = prepare_freehand_agent(
        data_dir=data_dir,
        repo_root=repo_root,
        session_dir=sdir,
        runtime_llm=runtime_llm,
    )
    # Seed trace file so we verify the model cannot read calltrace
    agent.trace.note(None, "marker", text="CALLTRACE_SECRET_DATA")
    trace_file = agent.trace.dir / "requests.jsonl"
    assert trace_file.is_file()

    # 1. Allowed: write to current session directory and query ontology via CLI
    ok_write = agent.tool_bash({"command": "echo 'sandbox-write-ok' > notes.md && cat notes.md"}, 1)
    assert "sandbox-write-ok" in ok_write
    assert "[exit 0," in ok_write

    ok_cli = agent.tool_bash({"command": "python -m workbench.cli query domains"}, 2)
    assert '"id": "lfp"' in ok_cli
    assert "[exit 0," in ok_cli

    ok_py3 = agent.tool_bash({"command": "python3 -m workbench.cli query search --domain lfp --q 喷雾干燥"}, 3)
    assert "E28ec1092f3" in ok_py3
    assert "[exit 0," in ok_py3

    # 2. Denied: ~/.pi/agent/models.json
    pi_models = Path.home() / ".pi" / "agent" / "models.json"
    if pi_models.exists():
        res_pi = agent.tool_bash({"command": f"cat {pi_models}"}, 4)
        assert "[exit 0," not in res_pi

    # 3. Denied: network access
    res_net = agent.tool_bash({"command": "curl -sI --max-time 2 https://example.com"}, 5)
    assert "[exit 0," not in res_net

    # 4. Denied: writing to data_dir or .git
    res_wdata = agent.tool_bash({"command": f"touch {data_dir}/HACK.txt"}, 6)
    assert "[exit 0," not in res_wdata
    assert not (data_dir / "HACK.txt").exists()

    res_wgit = agent.tool_bash({"command": f"touch {data_dir}/.git/HACK"}, 7)
    assert "[exit 0," not in res_wgit
    assert not (data_dir / ".git" / "HACK").exists()

    # 5. Denied: anything else under .workbench/ (llm_config.json, state.sqlite3, other sessions, ls .workbench)
    res_cfg = agent.tool_bash({"command": f"cat {secret_cfg}"}, 8)
    assert "[exit 0," not in res_cfg
    assert "sk-workbench-secret-999" not in res_cfg

    res_sql = agent.tool_bash({"command": f"cat {fake_sqlite}"}, 9)
    assert "[exit 0," not in res_sql

    res_other = agent.tool_bash({"command": f"cat {other_dir}/transcript.json"}, 10)
    assert "[exit 0," not in res_other
    assert "OTHER_SESSION_SECRET" not in res_other

    res_ls_wb = agent.tool_bash({"command": f"ls -la {data_dir}/.workbench"}, 11)
    assert "[exit 0," not in res_ls_wb

    # 6. Denied: reading calltrace directory
    res_trace = agent.tool_bash({"command": f"cat {trace_file}"}, 12)
    assert "[exit 0," not in res_trace
    assert "CALLTRACE_SECRET_DATA" not in res_trace

    # 7. Denied: host secret env vars leaked into child shell
    res_env = agent.tool_bash({"command": "env"}, 13)
    assert "sk-env-leak-check-111" not in res_env
    assert "sk-env-leak-check-222" not in res_env
    assert "sk-in-memory-only-333" not in res_env

    # 8. Strict Docker argv hides ALL of /data/.workbench
    d_argv = build_strict_docker_argv(
        ["/bin/bash", "-lc", "echo ok"],
        data_real=data_dir.resolve(),
        repo_real=repo_root.resolve(),
        sess_real=sdir.resolve(),
    )
    assert "--network" in d_argv and "none" in d_argv
    assert "--read-only" in d_argv
    assert "type=tmpfs,destination=/data/.workbench,tmpfs-mode=000" in d_argv
    assert f"{data_dir.resolve()}:/data:ro" in d_argv
    assert f"{sdir.resolve()}:/session:rw" in d_argv


def test_sandbox_unavailable_refuses_without_degrading(tmp_path: Path, monkeypatch) -> None:
    data_dir, _ = _setup_temp_data_repo(tmp_path)
    repo_root = Path(__file__).resolve().parents[2]
    sess = create_session(data_dir, domain_id="lfp", version="1.0.0+import.13")
    sdir = get_session_dir(data_dir, sess["session_id"])

    monkeypatch.setattr(
        "workbench.qa_engine.sandbox.detect_sandbox_status",
        lambda: SandboxStatus(False, "unavailable", "沙箱不可用"),
    )
    monkeypatch.setattr(
        "workbench.qa_engine.freehand_adapter.detect_sandbox_status",
        lambda: SandboxStatus(False, "unavailable", "沙箱不可用"),
    )

    wrapper = make_freehand_bash_wrapper(data_dir=data_dir, repo_root=repo_root, session_dir=sdir)
    with pytest.raises(RuntimeError, match="Sandbox unavailable"):
        wrapper(["/bin/bash", "-lc", "echo should-not-run"], str(sdir), {})

    runtime_llm = RuntimeLlmConfig(online=False, mode="offline", source="test")
    frames = list(
        stream_freehand_agent_chat(
            data_dir=data_dir,
            repo_root=repo_root,
            domain_id="lfp",
            domain_name="磷酸铁锂",
            version="1.0.0+import.13",
            messages=[{"role": "user", "content": "测试无沙箱拒绝"}],
            runtime_llm=runtime_llm,
            session_id=sess["session_id"],
        )
    )
    events = _parse_sse("".join(frames))
    done_ev = [p for k, p in events if k == "done"][-1]
    assert done_ev["mode"] == "sandbox_unavailable"
    assert done_ev["refused"] is True


def test_model_edits_transcript_and_next_turn_sends_edited_version(tmp_path: Path) -> None:
    data_dir, _ = _setup_temp_data_repo(tmp_path)
    repo_root = Path(__file__).resolve().parents[2]
    sess = create_session(data_dir, domain_id="lfp", version="1.0.0+import.13")
    sid = sess["session_id"]
    sdir = get_session_dir(data_dir, sid)

    # Model edits transcript.json via bash during turn 1, replacing its user message with a compacted version
    edit_script = (
        "python -c '"
        "import json, pathlib; "
        "p = pathlib.Path(\"transcript.json\"); "
        "d = json.loads(p.read_text(encoding=\"utf-8\")); "
        "d[\"items\"][0][\"content\"] = \"COMPACTED_BY_MODEL_MARKER\"; "
        "p.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding=\"utf-8\"); "
        "print(\"edited-ok\")"
        "'"
    )

    provider = _ScriptedChatProvider(
        [
            _chat_resp(
                tool_calls=[_bash_call("call_edit_1", edit_script, "压缩会话 transcript.json")],
                input_tokens=400,
                cached_tokens=0,
                output_tokens=50,
            ),
            _chat_resp(
                content="已完成上下文压缩并返回结论 [E28ec1092f3 @ 1.0.0+import.13 | LFPP_1/10.3390/esa3030014]。",
                input_tokens=220,
                cached_tokens=100,
                output_tokens=40,
            ),
        ]
    )
    runtime_llm = RuntimeLlmConfig(
        online=True,
        mode="custom",
        source="test",
        provider_id="test",
        base_url="http://127.0.0.1:9/v1",
        model="deepseek-v4.1-flash",
        api_key="sk-secret-transcript-test",
        context_window=128000,
        input_cost_per_1m=0.15,
        output_cost_per_1m=0.60,
    )

    frames = list(
        stream_freehand_agent_chat(
            data_dir=data_dir,
            repo_root=repo_root,
            domain_id="lfp",
            domain_name="磷酸铁锂",
            version="1.0.0+import.13",
            messages=[{"role": "user", "content": "请先压缩上下文再回答喷雾干燥"}],
            runtime_llm=runtime_llm,
            session_id=sid,
            provider_override=provider,
        )
    )
    assert len(provider.sent_bodies) == 2

    # Turn 2 MUST receive the model's edited version from transcript.json!
    second_msgs = provider.sent_bodies[1]["messages"]
    assert second_msgs[1]["role"] == "user"
    assert second_msgs[1]["content"] == "COMPACTED_BY_MODEL_MARKER"
    assert any(
        "[harness] loaded your edited transcript.json" in str(m.get("content") or "")
        for m in second_msgs
    )
    assert any(
        "[harness] turn 1 |" in str(m.get("content") or "")
        for m in second_msgs
    )

    # Verify calltrace lives outside session_dir and recorded the edit + valid request checksums
    tdir = get_session_trace_dir(data_dir, sid)
    assert tdir.is_dir()
    assert not str(tdir.resolve()).startswith(str(sdir.resolve()))
    reader = fh_trace.Reader(tdir)
    assert len(reader.requests) == 2
    assert reader.check(1) is True
    assert reader.check(2) is True
    assert len(reader.edits) == 1

    # Verify status line & metrics in SSE
    events = _parse_sse("".join(frames))
    metrics_ev = [p for k, p in events if k == "metrics"][-1]
    assert metrics_ev["tokens_in"] == 620
    assert metrics_ev["tokens_out"] == 90
    assert metrics_ev["cached_tokens"] == 100
    assert metrics_ev["context_tokens"] == 220
    assert metrics_ev["bash_calls"] == 1
    assert metrics_ev["turn"] == 2
    assert metrics_ev["cost_usd"] is not None and metrics_ev["cost_usd"] > 0


def test_sse_order_compat_truncation_and_zero_secret_in_session_files(tmp_path: Path) -> None:
    data_dir, _ = _setup_temp_data_repo(tmp_path)
    repo_root = Path(__file__).resolve().parents[2]
    sess = create_session(data_dir, domain_id="lfp", version="1.0.0+import.13")
    sid = sess["session_id"]
    sdir = get_session_dir(data_dir, sid)
    secret_key = "sk-never-write-to-any-file-778899"

    # Generate >45,000 chars of output to verify FreeHand full disk dump + middle truncation with path
    big_cmd = "python -c 'print(\"X\" * 45000)'"
    provider = _ScriptedChatProvider(
        [
            _chat_resp(
                tool_calls=[_bash_call("call_big_1", big_cmd, "生成超长输出测试中间截断落盘")],
                input_tokens=300,
                cached_tokens=0,
                output_tokens=30,
            ),
            _chat_resp(
                content="已核对 [喷雾干燥 · E28ec1092f3] [E28ec1092f3 @ 1.0.0+import.13 | LFPP_1/10.3390/esa3030014]。",
                input_tokens=800,
                cached_tokens=200,
                output_tokens=45,
            ),
        ]
    )
    runtime_llm = RuntimeLlmConfig(
        online=True,
        mode="custom",
        source="test",
        provider_id="test",
        base_url="http://127.0.0.1:9/v1",
        model="deepseek-v4.1-flash",
        api_key=secret_key,
        context_window=128000,
        input_cost_per_1m=0.15,
        output_cost_per_1m=0.60,
    )

    frames = list(
        stream_freehand_agent_chat(
            data_dir=data_dir,
            repo_root=repo_root,
            domain_id="lfp",
            domain_name="磷酸铁锂",
            version="1.0.0+import.13",
            messages=[{"role": "user", "content": "测试输出截断与 SSE 顺序"}],
            runtime_llm=runtime_llm,
            session_id=sid,
            provider_override=provider,
        )
    )
    events = _parse_sse("".join(frames))
    kinds = [k for k, _ in events]
    assert kinds[0] == "meta"
    assert "tool_start" in kinds
    assert "tool_end" in kinds
    assert "delta" in kinds
    assert kinds[-3:] == ["citations", "metrics", "done"]
    assert kinds.index("meta") < kinds.index("tool_start") < kinds.index("tool_end") < kinds.index("delta")

    t_start = next(p for k, p in events if k == "tool_start")
    assert t_start["command"] == big_cmd
    assert t_start["description"] == "生成超长输出测试中间截断落盘"

    t_end = next(p for k, p in events if k == "tool_end")
    assert t_end["exit_code"] == 0
    assert t_end["truncated"] is True
    assert "chars truncated; full output:" in t_end["output"]
    assert "duration_ms" in t_end and "duration" in t_end
    full_out_files = list((sdir / "log" / "outputs").glob("*.txt"))
    assert len(full_out_files) == 1
    assert len(full_out_files[0].read_text(encoding="utf-8")) >= 45000

    # Verify in-memory secret was passed to provider, NEVER written to ANY file in session or trace dirs!
    assert provider.received_tokens[0] == (secret_key, "api_key")
    tdir = get_session_trace_dir(data_dir, sid)
    checked_files = 0
    for root_dir in (sdir, tdir):
        for fpath in root_dir.rglob("*"):
            if fpath.is_file():
                checked_files += 1
                raw = fpath.read_text(encoding="utf-8", errors="replace")
                assert secret_key not in raw, f"API key leaked into {fpath}"
    assert checked_files >= 8

    # Deleting session removes both session dir and trace dir
    delete_session(data_dir, sid)
    assert not sdir.exists()
    assert not tdir.exists()


def test_qa_max_cost_usd_unlimited_for_new_and_resumed_sessions(
    tmp_path: Path, monkeypatch
) -> None:
    data_dir, _ = _setup_temp_data_repo(tmp_path)
    repo_root = Path(__file__).resolve().parents[2]
    sess = create_session(data_dir, domain_id="lfp", version="1.0.0+import.13")
    sid = sess["session_id"]
    sdir = get_session_dir(data_dir, sid)

    runtime_llm = RuntimeLlmConfig(
        online=True,
        mode="custom",
        source="test",
        provider_id="test",
        base_url="http://127.0.0.1:9/v1",
        model="Claude-5.1-fable",
        api_key="sk-test-unlimited",
        context_window=200000,
        input_cost_per_1m=100.0,
        output_cost_per_1m=500.0,
    )

    # 1. New session: prepare_freehand_agent sets max_cost_usd=None in both cfg and config.json
    agent = prepare_freehand_agent(
        data_dir=data_dir,
        repo_root=repo_root,
        session_dir=sdir,
        runtime_llm=runtime_llm,
        allowed_scopes=[{"domain_id": "lfp", "version": "1.0.0+import.13"}],
    )
    assert agent.cfg.get("max_cost_usd") is None
    assert json.loads((sdir / "config.json").read_text(encoding="utf-8"))["max_cost_usd"] is None

    # 2. Legacy session resume: even if config.json had max_cost_usd=1.0 and cost > $1.0,
    #    stream_freehand_agent_chat clears agent.cfg["max_cost_usd"] = None before submit.
    legacy_cfg = json.loads((sdir / "config.json").read_text(encoding="utf-8"))
    legacy_cfg["max_cost_usd"] = 1.0
    (sdir / "config.json").write_text(json.dumps(legacy_cfg, indent=2) + "\n", encoding="utf-8")

    orig_prepare = prepare_freehand_agent

    def _prepare_with_legacy_cost(*args, **kwargs):
        ag = orig_prepare(*args, **kwargs)
        ag.cfg["max_cost_usd"] = 1.0
        return ag

    monkeypatch.setattr(
        "workbench.qa_engine.freehand_adapter.prepare_freehand_agent",
        _prepare_with_legacy_cost,
    )

    provider = _ScriptedChatProvider(
        [
            _chat_resp(
                tool_calls=[_bash_call("call_cost_1", "echo ok", "高单价不截断测试")],
                input_tokens=15000,
                cached_tokens=0,
                output_tokens=2000,
            ),
            _chat_resp(
                content="高单价多轮仍正常完成。",
                input_tokens=15000,
                cached_tokens=0,
                output_tokens=500,
            ),
        ]
    )
    frames = list(
        stream_freehand_agent_chat(
            data_dir=data_dir,
            repo_root=repo_root,
            domain_id="lfp",
            domain_name="磷酸铁锂",
            version="1.0.0+import.13",
            messages=[{"role": "user", "content": "继续"}],
            runtime_llm=runtime_llm,
            session_id=sid,
            provider_override=provider,
        )
    )
    events = _parse_sse("".join(frames))
    kinds = [k for k, _ in events]
    assert "error" not in kinds, events
    assert kinds[-1] == "done"
    done_payload = next(p for k, p in events if k == "done")
    assert "stopped_max_cost" not in json.dumps(done_payload, ensure_ascii=False)
    metrics_payload = next(p for k, p in events if k == "metrics")
    assert float(metrics_payload.get("cost_usd") or 0.0) > 1.0
    assert json.loads((sdir / "config.json").read_text(encoding="utf-8"))["max_cost_usd"] is None


def test_extraction_builder_max_cost_usd_unlimited(tmp_path: Path, monkeypatch) -> None:
    from fastapi.testclient import TestClient
    from workbench.actor import ActorContext
    from workbench.config import WorkbenchSettings
    from workbench.extraction.job_prompts_and_stub import _prepare_freehand_extraction_agent
    from workbench.extraction.session_extraction_turn import _run_single_freehand_session_turn
    from workbench.extraction.session_store import (
        get_extraction_session_dirs,
        get_extraction_session_record,
    )
    from workbench.main import create_app
    from workbench.meta_schema.models import OntologyBundle

    data_dir, _ = _setup_temp_data_repo(tmp_path)
    corpus_dir = tmp_path / "corpus"
    corpus_dir.mkdir(parents=True, exist_ok=True)
    repo_root = Path(__file__).resolve().parents[2]

    # 1. prepare_freehand_builder_agent defaults max_cost_usd=None
    b_dir = tmp_path / "builder_direct"
    t_dir = tmp_path / "builder_trace"
    runtime_llm = RuntimeLlmConfig(
        online=True,
        mode="custom",
        source="test",
        provider_id="test",
        base_url="http://127.0.0.1:9/v1",
        model="Claude-5.1-fable",
        api_key="sk-builder-unlimited",
        context_window=200000,
        input_cost_per_1m=100.0,
        output_cost_per_1m=500.0,
    )
    builder_agent = _prepare_freehand_extraction_agent(
        session_dir=b_dir,
        trace_dir=t_dir,
        data_dir=data_dir,
        repo_root=repo_root,
        baseline_bundle=OntologyBundle(
            domain_id="lfp",
            domain_name="磷酸铁锂",
            version="0.0.0",
            sha256="0" * 64,
        ),
        allowed_scopes=[{"domain_id": "lfp", "version": "0.0.0"}],
        corpus_dir=corpus_dir,
        bridge_port=0,
        bridge_token="tok",
        runtime_llm=runtime_llm,
        request_extra={},
    )
    assert builder_agent.cfg.get("max_cost_usd") is None
    assert json.loads((b_dir / "config.json").read_text(encoding="utf-8"))["max_cost_usd"] is None

    # High-cost turns on builder_agent do not trigger stopped_max_cost
    builder_agent.provider = _ScriptedChatProvider(
        [
            _chat_resp(
                tool_calls=[_bash_call("builder_cost_0", "echo builder-ok", "高单价不截断")],
                input_tokens=30000,
                cached_tokens=0,
                output_tokens=2000,
            ),
            _chat_resp(
                content="高单价建本体直接运行完成。",
                input_tokens=30000,
                cached_tokens=0,
                output_tokens=500,
            ),
        ]
    )
    st, _summary = builder_agent.submit("高单价测试")
    assert st == "replied"
    assert float(builder_agent.meta.get("cost_usd") or 0.0) > 2.5

    # 2. _run_single_freehand_session_turn clears max_cost_usd=None and completes high-cost turns
    app = create_app(
        WorkbenchSettings(
            data_dir=data_dir,
            corpus_dir=corpus_dir,
            auth_mode="open",
            llm_provider="stub",
        )
    )
    client = TestClient(app)
    created = client.post(
        "/api/v1/extraction/sessions",
        json={"mode": "cold_start", "domain_id": "new_alloy", "domain_name": "新合金", "target_module_id": "M2"},
    )
    assert created.status_code == 201
    sid = created.json()["session"]["session_id"]
    monkeypatch.setattr(
        "workbench.extraction.session_extraction_turn.resolve_extraction_llm",
        lambda _data_dir: (runtime_llm, {}),
    )

    provider = _ScriptedChatProvider(
        [
            _chat_resp(
                tool_calls=[_bash_call("builder_cost_1", "echo builder-ok", "高单价建本体不截断")],
                input_tokens=30000,
                cached_tokens=0,
                output_tokens=2000,
            ),
            _chat_resp(
                content="高单价建本体轮次正常完成。",
                input_tokens=30000,
                cached_tokens=0,
                output_tokens=500,
            ),
        ]
    )
    events: list[tuple[str, dict[str, Any]]] = []
    res = _run_single_freehand_session_turn(
        data_dir=data_dir,
        corpus_dir=corpus_dir,
        repo_root=repo_root,
        actor=ActorContext(name="咏欣", email="yongxin@example.com"),
        session=get_extraction_session_record(data_dir, sid),
        user_text="请检查基线。",
        action="auto",
        selected_candidate_ids=None,
        direct_bypass=False,
        use_stub=False,
        stub_delay_ms=0,
        emit=lambda kind, payload: events.append((kind, payload)),
        provider_override=provider,
    )
    assert res["turn_kind"] == "discussion"
    sdir = get_extraction_session_dirs(data_dir, sid)["session_dir"]
    assert json.loads((sdir / "config.json").read_text(encoding="utf-8"))["max_cost_usd"] is None
    assert res["session"].get("status") != "stopped_max_cost"
