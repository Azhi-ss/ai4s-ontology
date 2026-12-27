"""Offline unit tests for harness-evolve v2 (qa_turn_controller & bounded turn self-heal)."""

from __future__ import annotations

from pathlib import Path
import queue
import threading
import time
from typing import Any

from workbench.qa_engine.freehand_adapter import run_agent_with_contract_heal
from workbench.qa_engine.qa_turn_controller import (
    detect_qa_output_anomalies,
    resolve_qa_reasoning_effort,
    wrap_tool_handlers_with_stall_breaker,
)


def test_resolve_qa_reasoning_effort_glm54_safety() -> None:
    assert resolve_qa_reasoning_effort("glm-5.4") == "low"
    assert resolve_qa_reasoning_effort("GLM-5.4", "medium") == "low"
    assert resolve_qa_reasoning_effort("glm-5.4", "none") == "low"
    assert resolve_qa_reasoning_effort("glm-5.4", "high") == "high"
    assert resolve_qa_reasoning_effort("qwen4-max") == "medium"
    assert resolve_qa_reasoning_effort("qwen4-max", "none") is None


def test_stall_breaker_caches_duplicates_and_flags_k2_zero_hits() -> None:
    call_count = 0

    def _fake_read(args: dict[str, Any], _idx: int) -> str:
        nonlocal call_count
        call_count += 1
        return "0 命中：在已锁定领域未检索到匹配内容。"

    wrapped = wrap_tool_handlers_with_stall_breaker({"library_read": _fake_read}, zero_hit_threshold=2)
    fn = wrapped["library_read"]

    r1 = fn({"action": "search", "query": "q1"}, 1)
    assert "熔断提示" not in r1
    r1_dup = fn({"action": "search", "query": "q1"}, 2)
    assert "重复调用拦截" in r1_dup
    assert call_count == 1
    r2 = fn({"action": "search", "query": "q2"}, 3)
    assert "K-strike 零命中熔断提示" in r2
    assert call_count == 2


def test_detect_qa_output_anomalies_and_bounded_heal(tmp_path: Path) -> None:
    dup_para = (
        "这是一段用于测试重复段落检测的较长工程分析正文内容，包含充分的中文词汇与工艺参数描述，"
        "用于验证当模型意外重复输出整段分析时能够被确定性契约门禁准确拦截。"
    )
    bad_ans = (
        f"{dup_para}\n\n{dup_para}\n\n"
        "```qa-chart\n"
        '{"title":"T","x_axis":["A","B"],"series":[{"name":"S","data":[502,695]}]}\n'
        "```\n\n```json\n{}\n```"
    )
    cites = [{"ref": 1, "source_type": "library", "quote_kind": "verbatim_quote", "quote": "Peak strength reached 502 MPa."}]
    anoms = detect_qa_output_anomalies(answer_text=bad_ans, verified_citations=cites, redirect_objs=[])
    joined = " | ".join(anoms)
    assert "empty_code_block" in joined
    assert "duplicated_prose" in joined
    assert "ungrounded_chart_numbers" in joined and "695" in joined

    leaky_refusal = "当前所选领域的入库文献未涉及该工艺，仅有 550 °C 保温 3 h 的热解路线。"
    ref_anoms = detect_qa_output_anomalies(answer_text=leaky_refusal, verified_citations=[], redirect_objs=[])
    assert any("refusal_padded_with_unrelated_numbers" in x for x in ref_anoms)

    synthetic_scope = [{"domain_id": "demo_domain", "version": "1.0.0", "module_id": "M1"}]

    class _HealAgent:
        def __init__(self, first_reply: str) -> None:
            self.cfg: dict[str, Any] = {"max_turns": 12}
            self.seen_max_turns: list[int] = []
            self._first_reply = first_reply

        def submit(self, prompt: str) -> tuple[str, str]:
            self.seen_max_turns.append(int(self.cfg["max_turns"]))
            if len(self.seen_max_turns) == 1:
                return "replied", self._first_reply
            return "replied", "修复后的干净回答。"

    ag = _HealAgent("结论 [99]")
    st, ans, healed, issues = run_agent_with_contract_heal(
        agent=ag,
        submit_text="q",
        variant="v2",
        is_offline=False,
        cancel_ev=threading.Event(),
        emitted_chunks=[],
        ev_queue=queue.Queue(),
        data_dir=tmp_path,
        session_dir=tmp_path,
        persisted_scopes=synthetic_scope,
        corpus_dir=None,
        web_search_enabled=False,
        bridge=None,
        primary_mod="M1",
        default_max_turns=12,
        deadline_monotonic=time.monotonic() + 60.0,
    )
    assert healed is True
    assert ag.seen_max_turns == [12, 4]
    assert ag.cfg["max_turns"] == 12
    assert "修复后的干净回答" in ans

    # Tight deadline (<18s remaining) skips heal cleanly and surfaces integrated anomaly issue
    ag2 = _HealAgent(leaky_refusal)
    st2, ans2, healed2, issues2 = run_agent_with_contract_heal(
        agent=ag2,
        submit_text="q",
        variant="v2",
        is_offline=False,
        cancel_ev=threading.Event(),
        emitted_chunks=[],
        ev_queue=queue.Queue(),
        data_dir=tmp_path,
        session_dir=tmp_path,
        persisted_scopes=synthetic_scope,
        corpus_dir=None,
        web_search_enabled=False,
        bridge=None,
        primary_mod="M1",
        default_max_turns=12,
        deadline_monotonic=time.monotonic() + 10.0,
    )
    assert healed2 is False
    assert st2 == "replied"
    assert any("refusal_padded_with_unrelated_numbers" in x for x in issues2)
