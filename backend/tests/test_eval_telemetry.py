"""Offline unit & integration tests for QA eval_telemetry extraction and SCHEMA.md trace conversion."""

from __future__ import annotations

import json
from pathlib import Path
import platform
from typing import Any

import pytest

from workbench.qa_engine.eval_telemetry import (
    build_eval_trace_turns,
    build_turn_metrics_and_telemetry,
    extract_turn_journal_telemetry,
    snapshot_journal_line_count,
)
from workbench.qa_engine.freehand_adapter import stream_freehand_agent_chat
from workbench.qa_engine.freehand_runtime import providers as fh_providers
from workbench.qa_engine.llm_config import RuntimeLlmConfig
from workbench.qa_engine.sandbox import detect_sandbox_status
from workbench.qa_engine.sessions import get_session, get_session_dir

from test_fulltext_qa import _seed_corpus_and_manifests
from test_qa_graph_scope import _parse_sse


def test_journal_telemetry_multi_turn_slice_and_incomplete(tmp_path: Path) -> None:
    """Verify journal line slicing isolates current turn served_models, incomplete flag, and tool errors."""
    sdir = tmp_path / "chat_slice"
    log_dir = sdir / "log"
    log_dir.mkdir(parents=True)
    jpath = log_dir / "journal.jsonl"

    turn1_events = [
        {"kind": "user", "turn": 0, "text": "旧轮次问题"},
        {
            "kind": "model_call",
            "turn": 1,
            "model": "Old-Model-v0",
            "request_model": "DeepSeek-V4.1-Flash",
            "status": "completed",
            "input_tokens": 100,
            "cached_tokens": 0,
            "cache_write_tokens": 0,
            "output_tokens": 20,
            "reasoning_tokens": 5,
            "latency_s": 0.4,
            "incomplete": None,
        },
        {"kind": "assistant", "turn": 1, "text": "旧回答"},
    ]
    jpath.write_text(
        "\n".join(json.dumps(e, ensure_ascii=False) for e in turn1_events) + "\n",
        encoding="utf-8",
    )
    offset = snapshot_journal_line_count(sdir)
    assert offset == 3

    turn2_events = [
        {"kind": "user", "turn": 1, "text": "新轮次问题"},
        {
            "kind": "model_call",
            "turn": 2,
            "model": "DeepSeek-V4.1-Flash-202612",
            "request_model": "DeepSeek-V4.1-Flash",
            "status": "incomplete",
            "input_tokens": 420,
            "cached_tokens": 120,
            "cache_write_tokens": 80,
            "output_tokens": 150,
            "reasoning_tokens": 45,
            "latency_s": 1.35,
            "incomplete": {"reason": "length"},
        },
        {"kind": "tool_call", "turn": 2, "tool": "bash", "args": '{"command":"ls"}'},
        {"kind": "tool_result", "turn": 2, "tool": "bash", "exit_code": 1, "killed": False, "duration_s": 0.1},
        {
            "kind": "model_call",
            "turn": 3,
            "model": "DeepSeek-V4.1-Flash-202612",
            "request_model": "DeepSeek-V4.1-Flash",
            "status": "completed",
            "input_tokens": 600,
            "cached_tokens": 400,
            "cache_write_tokens": 20,
            "output_tokens": 90,
            "reasoning_tokens": 10,
            "latency_s": 0.85,
            "incomplete": None,
        },
        {"kind": "assistant", "turn": 3, "text": "最终回答"},
    ]
    with jpath.open("a", encoding="utf-8") as fh:
        for e in turn2_events:
            fh.write(json.dumps(e, ensure_ascii=False) + "\n")

    info = extract_turn_journal_telemetry(sdir, start_line=offset)
    assert info["served_models"] == ["DeepSeek-V4.1-Flash-202612"]
    assert info["served_model"] == "DeepSeek-V4.1-Flash-202612"
    assert info["had_incomplete"] is True
    assert info["journal_model_calls"] == 2
    assert info["journal_tool_calls"] == 1
    assert info["journal_tool_errors"] == 1
    assert info["journal_latency_s"] == pytest.approx(2.2, abs=1e-3)
    assert info["journal_usage"] == {
        "input_tokens": 1020,
        "output_tokens": 240,
        "cache_read_input_tokens": 520,
        "cache_creation_input_tokens": 100,
        "reasoning_output_tokens": 55,
    }


def test_metrics_preserve_zero_raw_usage_without_approx_overwrite(tmp_path: Path) -> None:
    """Ensure raw API usage stays 0 with tokens_estimated=True rather than being overwritten by approx_tokens."""
    sdir = tmp_path / "chat_zero"
    sdir.mkdir()
    llm = RuntimeLlmConfig(online=False, mode="offline", source="test", model="offline-stub")

    metrics, telemetry = build_turn_metrics_and_telemetry(
        session_dir=sdir,
        before_meta={"turn": 0, "input_tokens": 0, "output_tokens": 0},
        after_meta={"turn": 2, "input_tokens": 0, "output_tokens": 0, "bash_calls": 1, "tool_calls": 1},
        journal_start_line=0,
        fh_status="stopped_max_turns",
        wall_clock_s=1.2346,
        runtime_llm=llm,
        submit_text="一个较长的用户问题字符串用于测试估算回退",
        answer_text="离线回答内容",
        tool_steps=[{"tool": "bash", "exit_code": 0}],
        is_offline=True,
        citation_verify_ms=3.5,
    )

    assert telemetry["tokens_estimated"] is True
    assert telemetry["usage"] == {
        "input_tokens": 0,
        "output_tokens": 0,
        "cache_read_input_tokens": 0,
        "cache_creation_input_tokens": 0,
        "reasoning_output_tokens": 0,
    }
    assert telemetry["stop_reason"] == "stopped_max_turns"
    assert telemetry["served_model"] is None
    assert telemetry["served_models"] == []
    assert telemetry["turns"] == 2
    assert telemetry["tool_calls"] == 1
    assert telemetry["wall_clock_s"] == 1.235
    # UI display compatibility still gets positive tokens_in/out while raw usage stays strictly 0
    assert metrics["tokens_in"] > 0
    assert metrics["usage"] == telemetry["usage"]
    assert metrics["tokens_estimated"] is True
    assert metrics["stop_reason"] == "stopped_max_turns"


def test_build_eval_trace_turns_from_journal_and_transcript_fallback(tmp_path: Path) -> None:
    """Verify SCHEMA.md Turn[] conversion from journal.jsonl + output files AND transcript.json fallback."""
    # 1. Journal path
    sdir = tmp_path / "chat_journal"
    out_dir = sdir / "log" / "outputs"
    out_dir.mkdir(parents=True)
    (sdir / "prompt.md").write_text("System prompt text.\n", encoding="utf-8")
    tool_out_file = out_dir / "t001_c1.txt"
    tool_out_file.write_text("$ cat CATALOG.md\n# Catalog line 1\n", encoding="utf-8")

    j_events = [
        {"kind": "user", "turn": 0, "text": "什么是连铸？"},
        {"kind": "reasoning", "turn": 1, "text": "先查目录"},
        {"kind": "tool_call", "turn": 1, "tool": "bash", "args": '{"command":"cat CATALOG.md"}'},
        {
            "kind": "tool_result",
            "turn": 1,
            "tool": "bash",
            "exit_code": 0,
            "killed": False,
            "duration_s": 0.2,
            "output": str(tool_out_file),
        },
        {"kind": "reasoning", "turn": 2, "text": "组织结论"},
        {"kind": "assistant", "turn": 2, "text": "连铸是将钢水连续浇注成铸坯的工艺[1]。"},
    ]
    (sdir / "log" / "journal.jsonl").write_text(
        "\n".join(json.dumps(e, ensure_ascii=False) for e in j_events) + "\n",
        encoding="utf-8",
    )

    turns = build_eval_trace_turns(sdir)
    roles = [t["role"] for t in turns]
    assert roles == ["system", "user", "tool_call", "tool_result", "assistant"]
    assert turns[2]["name"] == "bash"
    assert turns[2]["thinking"] == "先查目录"
    assert '"command": "cat CATALOG.md"' in turns[2]["content"]
    assert "# Catalog line 1" in turns[3]["content"]
    assert "[exit 0, 0.2s]" in turns[3]["content"]
    assert turns[4]["thinking"] == "组织结论"

    # 2. Transcript fallback when journal.jsonl is absent
    sdir2 = tmp_path / "chat_transcript"
    sdir2.mkdir()
    (sdir2 / "prompt.md").write_text("Fallback system prompt.", encoding="utf-8")
    transcript = {
        "items": [
            {"role": "user", "content": "查询淬火"},
            {
                "role": "assistant",
                "content": "",
                "reasoning_content": "先搜索",
                "tool_calls": [
                    {
                        "id": "call_1",
                        "type": "function",
                        "function": {"name": "bash", "arguments": '{"command":"rg 淬火"}'},
                    }
                ],
            },
            {"role": "tool", "tool_call_id": "call_1", "content": "命中第 12 行"},
            {"role": "assistant", "content": "淬火结果如下。"},
        ]
    }
    (sdir2 / "transcript.json").write_text(
        json.dumps(transcript, ensure_ascii=False), encoding="utf-8"
    )

    turns2 = build_eval_trace_turns(sdir2)
    assert [t["role"] for t in turns2] == ["system", "user", "tool_call", "tool_result", "assistant"]
    assert turns2[2]["name"] == "bash"
    assert turns2[2]["thinking"] == "先搜索"
    assert turns2[3]["name"] == "bash"
    assert turns2[3]["content"] == "命中第 12 行"


class _FakeServedTelemetryProvider(fh_providers.Chat):
    """Offline fake provider emitting realistic served model, 5-field usage, and an incomplete cut-off."""

    def __init__(self) -> None:
        self._step = 0

    def send(self, agent: Any, token: str | None, kind: str) -> dict[str, Any]:
        del token, kind
        self._step += 1
        if self._step == 1:
            return {
                "model": "DeepSeek-V4.1-Flash-served-snap",
                "status": "completed",
                "output": {
                    "role": "assistant",
                    "content": "",
                    "tool_calls": [
                        {
                            "id": "call_1",
                            "type": "function",
                            "function": {
                                "name": "bash",
                                "arguments": json.dumps(
                                    {"command": "head -n 5 ./CATALOG.md"}, ensure_ascii=False
                                ),
                            },
                        }
                    ],
                },
                "usage": {
                    "input_tokens": 500,
                    "input_tokens_details": {"cached_tokens": 100, "cache_write_tokens": 50},
                    "output_tokens": 40,
                    "output_tokens_details": {"reasoning_tokens": 12},
                },
            }
        if self._step == 2:
            # First answer hit output limit (`status == "incomplete"`), causing FreeHand to continue
            return {
                "model": "DeepSeek-V4.1-Flash-served-snap",
                "status": "incomplete",
                "incomplete_details": {"reason": "length"},
                "output": {"role": "assistant", "content": "前半段未完"},
                "usage": {
                    "input_tokens": 650,
                    "input_tokens_details": {"cached_tokens": 450, "cache_write_tokens": 30},
                    "output_tokens": 60,
                    "output_tokens_details": {"reasoning_tokens": 20},
                },
            }
        return {
            "model": "DeepSeek-V4.1-Flash-served-snap",
            "status": "completed",
            "output": {"role": "assistant", "content": "当前所选领域的入库文献未涉及该内容。"},
            "usage": {
                "input_tokens": 700,
                "input_tokens_details": {"cached_tokens": 600, "cache_write_tokens": 0},
                "output_tokens": 25,
                "output_tokens_details": {"reasoning_tokens": 8},
            },
        }


def test_stream_freehand_chat_exposes_served_model_usage_and_trace(tmp_path: Path) -> None:
    """End-to-end offline test verifying stream_freehand_agent_chat emits lossless eval telemetry."""
    status = detect_sandbox_status()
    if platform.system().lower() == "darwin":
        assert status.available
    if not status.available:
        pytest.skip("Sandbox unavailable")

    data_dir, _ = _seed_corpus_and_manifests(tmp_path)
    repo_root = Path(__file__).resolve().parents[2]
    runtime_llm = RuntimeLlmConfig(
        online=True,
        mode="custom",
        source="test",
        provider_id="gpugeek",
        base_url="https://api.example.invalid/v1",
        model="DeepSeek-V4.1-Flash",
        api_key="test-fake-key-never-called",
    )
    scopes = [{"domain_id": "steel", "version": "0.4", "display_name": "钢铁"}]

    frames = list(
        stream_freehand_agent_chat(
            data_dir=data_dir,
            repo_root=repo_root,
            scopes=scopes,
            messages=[{"role": "user", "content": "测试可观测性透出"}],
            runtime_llm=runtime_llm,
            web_search_enabled=False,
            provider_override=_FakeServedTelemetryProvider(),
        )
    )
    events = _parse_sse("".join(frames))
    done_ev = next(p for k, p in events if k == "done")
    metrics_ev = next(p for k, p in events if k == "metrics")

    assert done_ev["model"] == "DeepSeek-V4.1-Flash"
    assert done_ev["served_model"] == "DeepSeek-V4.1-Flash-served-snap"
    assert done_ev["served_models"] == ["DeepSeek-V4.1-Flash-served-snap"]
    assert done_ev["stop_reason"] == "replied"
    assert done_ev["had_incomplete"] is True
    assert done_ev["tokens_estimated"] is False
    assert done_ev["turns"] == 3
    assert done_ev["tool_calls"] == 1
    assert done_ev["usage"] == {
        "input_tokens": 1850,
        "output_tokens": 125,
        "cache_read_input_tokens": 1150,
        "cache_creation_input_tokens": 80,
        "reasoning_output_tokens": 40,
    }
    assert metrics_ev["cache_write_tokens"] == 80
    assert metrics_ev["usage"] == done_ev["usage"]
    assert metrics_ev["served_model"] == "DeepSeek-V4.1-Flash-served-snap"

    sid = done_ev["session_id"]
    sess = get_session(data_dir, sid)
    last_msg = sess["messages"][-1]
    assert last_msg["served_model"] == "DeepSeek-V4.1-Flash-served-snap"
    assert last_msg["stop_reason"] == "replied"
    assert last_msg["eval_telemetry"]["usage"] == done_ev["usage"]

    sdir = get_session_dir(data_dir, sid)
    trace_turns = build_eval_trace_turns(sdir)
    assert trace_turns[0]["role"] == "system"
    assert any(t["role"] == "tool_call" and t["name"] == "bash" for t in trace_turns)
    assert any(t["role"] == "tool_result" and t["name"] == "bash" for t in trace_turns)
    assert trace_turns[-1]["role"] == "assistant"
