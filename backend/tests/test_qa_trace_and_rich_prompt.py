"""Tests for QA `trace_steps` classification, path sanitization, SSE streaming, persistence, and rich media prompt conventions."""

from __future__ import annotations

import json
from pathlib import Path
import platform

import pytest

from workbench.qa_engine.freehand_adapter import (
    build_domain_context_block,
    stream_freehand_agent_chat,
)
from workbench.qa_engine.llm_config import RuntimeLlmConfig
from workbench.qa_engine.sandbox import detect_sandbox_status
from workbench.qa_engine.sessions import create_session, get_session, get_session_dir
from workbench.qa_engine.trace_extractor import (
    classify_bash_step,
    extract_trace_step,
    sanitize_command_summary,
)

from test_fulltext_qa import _seed_corpus_and_manifests
from test_qa_graph_scope import _parse_sse


def test_trace_step_classification_sanitization_and_hits(tmp_path: Path) -> None:
    """Verify all 5 trace step categories, path redaction, library_hits, and web_query extraction."""
    data_dir = tmp_path / "ontology-data"
    repo_root = tmp_path / "repo-root"
    session_dir = data_dir / ".workbench" / "sessions" / "chat_test123"
    session_dir.mkdir(parents=True, exist_ok=True)

    # 1. 馆藏目录
    s1 = extract_trace_step(
        step=1,
        command=f"cat {session_dir}/CATALOG.md",
        duration_ms=14,
        data_dir=data_dir,
        repo_root=repo_root,
        session_dir=session_dir,
    )
    assert s1["step"] == 1
    assert s1["kind"] == "馆藏目录"
    assert str(tmp_path) not in s1["command_summary"]
    assert s1["library_hits"] == []
    assert "web_query" not in s1

    # 2. 馆藏检索
    s2 = extract_trace_step(
        step=2,
        command=f'rg -n "转炉|连铸" {data_dir}/domains/steel/parsed/*.md',
        output=f"{data_dir}/domains/steel/parsed/STEEL_N08.md:120:BOF\n{data_dir}/domains/steel/parsed/E10.md:18:LF",
        duration_ms=28,
        data_dir=data_dir,
        repo_root=repo_root,
        session_dir=session_dir,
    )
    assert s2["kind"] == "馆藏检索"
    assert str(tmp_path) not in s2["command_summary"]
    assert "domains/steel/parsed/*.md" in s2["command_summary"]
    assert s2["library_hits"] == ["STEEL_N08", "E10"]

    # 3. 原文精读
    s3 = extract_trace_step(
        step=3,
        command=f"sed -n '45,90p' {data_dir}/domains/steel/parsed/STEEL_N08.md",
        output="[¶4] Slab reheating furnace temperature control.",
        duration_ms=9,
        data_dir=data_dir,
        repo_root=repo_root,
        session_dir=session_dir,
    )
    assert s3["kind"] == "原文精读"
    assert str(tmp_path) not in s3["command_summary"]
    assert s3["library_hits"] == ["STEEL_N08"]

    # 4. 联网检索
    s4 = extract_trace_step(
        step=4,
        command='python3 qa_search.py search "LiFePO4 carbothermal sintering rate capability" --limit 5',
        output='{"academic_results": []}',
        duration_ms=412,
        data_dir=data_dir,
        repo_root=repo_root,
        session_dir=session_dir,
    )
    assert s4["kind"] == "联网检索"
    assert s4["web_query"] == "LiFePO4 carbothermal sintering rate capability"
    assert "LiFePO4 carbothermal sintering rate capability" in s4["command_summary"]

    # 5. 数据分析 (including heredoc redaction on citations.json / python analysis)
    s5 = extract_trace_step(
        step=5,
        command="cat > citations.json <<'EOF'\n[{\"ref\": 1, \"source_id\": \"E10\"}]\nEOF",
        duration_ms=6,
        data_dir=data_dir,
        repo_root=repo_root,
        session_dir=session_dir,
    )
    assert s5["kind"] == "数据分析"
    assert "EOF" not in s5["command_summary"]
    assert "citations.json" in s5["command_summary"]
    assert s5["library_hits"] == ["E10"]

    assert classify_bash_step("python3 /private/var/folders/xx/calc.py") == "数据分析"
    redacted = sanitize_command_summary(
        "python3 /Users/dp/secret/path/calc.py /private/var/folders/ab/tmp123/out.json"
    )
    assert "/Users/dp" not in redacted
    assert "/private/var/folders" not in redacted


def test_trace_steps_sse_streaming_and_session_persistence(tmp_path: Path) -> None:
    """Verify `trace_steps` streams via SSE and persists inside `.ui_messages.json` across `get_session` reloads."""
    status = detect_sandbox_status()
    if platform.system().lower() == "darwin":
        assert status.available
    if not status.available:
        pytest.skip("Sandbox unavailable")

    data_dir, _ = _seed_corpus_and_manifests(tmp_path)
    repo_root = Path(__file__).resolve().parents[2]
    runtime_llm = RuntimeLlmConfig(online=False, mode="offline", source="test", model="offline")
    scopes = [{"domain_id": "steel", "version": "0.4", "display_name": "钢铁"}]

    frames = list(
        stream_freehand_agent_chat(
            data_dir=data_dir,
            repo_root=repo_root,
            scopes=scopes,
            messages=[{"role": "user", "content": "22MnB5 热冲压铝硅镀层厚度标准是多少？"}],
            runtime_llm=runtime_llm,
            web_search_enabled=True,
        )
    )
    events = _parse_sse("".join(frames))
    tool_starts = [p for k, p in events if k == "tool_start"]
    tool_ends = [p for k, p in events if k == "tool_end"]
    done_ev = next(p for k, p in events if k == "done")

    assert len(tool_starts) >= 2
    assert "trace_step" in tool_starts[0]
    assert tool_starts[0]["trace_step"]["step"] == 1
    assert tool_starts[0]["trace_step"]["kind"] in {
        "馆藏目录",
        "馆藏检索",
        "原文精读",
        "联网检索",
        "数据分析",
    }

    assert len(tool_ends) == len(tool_starts)
    done_traces = done_ev["trace_steps"]
    assert isinstance(done_traces, list) and len(done_traces) == len(tool_ends)
    assert any(st["kind"] == "联网检索" and st.get("web_query") for st in done_traces)

    # Verify persisted `.ui_messages.json` and `get_session` reload
    sid = done_ev["session_id"]
    sdir = get_session_dir(data_dir, sid)
    raw_ui = json.loads((sdir / ".ui_messages.json").read_text(encoding="utf-8"))
    asst_msg = next(m for m in raw_ui if m["role"] == "assistant")
    assert asst_msg["trace_steps"] == done_traces

    reloaded = get_session(data_dir, sid)
    reloaded_asst = next(m for m in reloaded["messages"] if m["role"] == "assistant")
    assert reloaded_asst["trace_steps"] == done_traces

    # Also verify legacy session without `trace_steps` gets synthesized cleanly on `get_session`
    legacy = create_session(data_dir, scopes=[{"domain_id": "steel", "version": "0.4"}])
    lsdir = get_session_dir(data_dir, legacy["session_id"])
    (lsdir / ".ui_messages.json").write_text(
        json.dumps(
            [
                {"id": "u1", "role": "user", "content": "材料批次"},
                {
                    "id": "a1",
                    "role": "assistant",
                    "content": "材料批次定义 [1]。",
                    "tools": [
                        {
                            "id": "bash_1",
                            "tool": "bash",
                            "command": f"rg -n 材料批次 {data_dir}/domains/steel/parsed/E10.md",
                            "duration_ms": 17,
                            "output": "hit",
                        }
                    ],
                },
            ],
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    legacy_loaded = get_session(data_dir, legacy["session_id"])
    synth_steps = legacy_loaded["messages"][1]["trace_steps"]
    assert len(synth_steps) == 1
    assert synth_steps[0]["kind"] == "馆藏检索"
    assert synth_steps[0]["library_hits"] == ["E10"]
    assert str(tmp_path) not in synth_steps[0]["command_summary"]


def test_workspace_context_rich_media_and_anti_hallucination_rules() -> None:
    """Verify `<workspace_context>` specifies core thesis, LaTeX, qa-flow, qa-chart, and strict anti-hallucination."""
    ctx = build_domain_context_block("lfp", "磷酸铁锂", "1.0.0+import.13", web_search_enabled=True)
    assert "核心论断" in ctx
    assert "LaTeX" in ctx and "$$" in ctx
    assert "```qa-flow" in ctx
    assert "```qa-chart" in ctx
    assert "严禁为凑图捏造虚构数据" in ctx
    assert "严禁在正文或图块中输出任何英文驼峰类/关系编码" in ctx
