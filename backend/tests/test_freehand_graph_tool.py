"""Tests for explicit FreeHand `ontology_graph` Function Calling tool, batching, disk output, and scope isolation."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from workbench.qa_engine.freehand_adapter import (
    prepare_freehand_agent,
    stream_freehand_agent_chat,
)
from workbench.qa_engine.freehand_runtime import providers as fh_providers
from workbench.qa_engine.graph_tool import (
    GRAPH_TOOL_NAME,
    OntologyGraphExecutor,
    ontology_graph_tool_spec,
    synthesize_graph_description,
)
from workbench.qa_engine.llm_config import RuntimeLlmConfig
from workbench.qa_engine.sessions import create_session, get_session_dir

from test_freehand_vendor import _parse_sse
from test_qa_graph_scope import _setup_multi_domain_repo


class _ScriptedGraphChatProvider(fh_providers.Chat):
    def __init__(self, turns: list[dict[str, Any]]) -> None:
        self._turns = list(turns)
        self.sent_bodies: list[dict[str, Any]] = []

    def send(self, agent: Any, token: str | None, kind: str) -> dict[str, Any]:
        body = self.body(agent)
        agent.sending(body, "messages")
        self.sent_bodies.append(body)
        resp = self._turns[len(self.sent_bodies) - 1]
        content = (resp.get("output") or {}).get("content")
        if isinstance(content, str) and content and not (resp.get("output") or {}).get("tool_calls"):
            agent._on_stream("response.output_text.delta", {"delta": content})
            agent._on_stream("response.output_item.done", {})
            agent._on_stream("response.completed", {})
        return resp


def _graph_tool_call(call_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": call_id,
        "type": "function",
        "function": {
            "name": GRAPH_TOOL_NAME,
            "arguments": json.dumps(payload, ensure_ascii=False),
        },
    }


def _resp(
    *,
    content: str = "",
    tool_calls: list[dict[str, Any]] | None = None,
    in_tok: int = 500,
    cached_tok: int = 0,
    out_tok: int = 60,
) -> dict[str, Any]:
    msg: dict[str, Any] = {"role": "assistant", "content": content}
    if tool_calls:
        msg["tool_calls"] = tool_calls
    return {
        "output": msg,
        "usage": {
            "input_tokens": in_tok,
            "input_tokens_details": {"cached_tokens": cached_tok, "cache_write_tokens": 0},
            "output_tokens": out_tok,
            "output_tokens_details": {"reasoning_tokens": 0},
        },
        "model": "deepseek-v4.1-flash",
        "status": "completed",
        "refusal": None,
        "incomplete_details": None,
    }


def test_ontology_graph_executor_actions_batching_and_scope_isolation(tmp_path: Path) -> None:
    data_dir = _setup_multi_domain_repo(tmp_path)
    locked = [
        {"domain_id": "lfp", "version": "1.0.0+import.13"},
        {"domain_id": "steel", "version": "0.4"},
    ]
    ex = OntologyGraphExecutor(data_dir=data_dir, allowed_scopes=locked)

    # 1. Overview only exposes locked scopes (lfp@1.0.0+import.13 and steel@0.4; alu is excluded)
    ov, rc = ex.execute({"action": "overview", "description": "查看已锁定图谱概览"})
    assert rc == 0 and ov["ok"] is True
    assert [(g["domain_id"], g["version"]) for g in ov["graphs"]] == [
        ("lfp", "1.0.0+import.13"),
        ("steel", "0.4"),
    ]

    # 2. Cross-scope search (omitting domain searches locked scopes only, never alu)
    sr, rc = ex.execute({"action": "search", "query": "批次", "description": "跨锁定图谱检索批次"})
    assert rc == 0 and sr["ok"] is True
    hit_doms = {h["domain_id"] for h in sr["hits"]}
    assert "alu" not in hit_doms
    assert "steel" in hit_doms

    # 3. Unauthorized domain and unauthorized version are strictly rejected
    bad_dom, rc_dom = ex.execute(
        {"action": "search", "domain": "alu", "query": "熔炼", "description": "尝试越权访问铝图谱"}
    )
    assert rc_dom == 1 and bad_dom["ok"] is False
    assert "越权查询被拒绝" in bad_dom["error"]

    bad_ver, rc_ver = ex.execute(
        {
            "action": "inspect",
            "domain": "lfp",
            "version": "1.0.0+import.14",
            "term": "喷雾干燥",
            "description": "尝试越权访问未锁定版本",
        }
    )
    assert rc_ver == 1 and bad_ver["ok"] is False
    assert "越权查询被拒绝" in bad_ver["error"]

    # 4. Domain-knowledge inspect (clean domain view by default; modeling diagnostics opt-in) + batch queries
    batch_res, rc_batch = ex.execute(
        {
            "description": "一次性批量核查喷雾干燥详情、路径、关系签名与规则",
            "queries": [
                {"action": "inspect", "domain": "lfp", "terms": ["喷雾干燥", "水分"]},
                {"action": "inspect", "domain": "lfp", "term": "喷雾干燥", "include_modeling": True},
                {"action": "paths", "domain": "lfp", "start": "喷雾干燥", "target": "水分", "include_schema": True},
                {"action": "relations", "domain": "lfp"},
                {"action": "gaps", "domain": "lfp"},
                {"action": "rules", "domain": "lfp"},
            ],
        }
    )
    assert rc_batch == 0 and batch_res["ok"] is True
    assert batch_res["batch_count"] == 6
    inspected_items = batch_res["results"][0]["items"]
    assert len(inspected_items) == 2
    spray = next(i for i in inspected_items if i["code"] == "E28ec1092f3")
    assert spray["ancestors"]
    # Default domain mode omits internal modeling noise
    assert "asserted_relations" not in spray
    assert "inherited_schema_relations" not in spray
    assert "layer" not in spray
    # Opt-in include_modeling=True exposes full schema/governance diagnostics
    spray_modeling = batch_res["results"][1]
    assert "inherited_schema_relations" in spray_modeling
    assert "audit_status" in spray_modeling
    assert batch_res["results"][2]["paths"]
    assert batch_res["results"][3]["total_relations"] >= 1
    assert "rules_text" in batch_res["results"][5]


def test_freehand_agent_streams_ontology_graph_persists_output_and_truncates(tmp_path: Path) -> None:
    data_dir = _setup_multi_domain_repo(tmp_path)
    repo_root = Path(__file__).resolve().parents[2]
    scopes = [{"domain_id": "lfp", "version": "1.0.0+import.13"}]
    sess = create_session(data_dir, scopes=scopes)
    sid = sess["session_id"]
    sdir = get_session_dir(data_dir, sid)

    spec = ontology_graph_tool_spec()
    assert spec["name"] == GRAPH_TOOL_NAME
    assert "description" in spec["parameters"]["required"]
    assert "喷雾干燥" in synthesize_graph_description({"action": "inspect", "term": "喷雾干燥"})
    assert "批量执行 2 项" in synthesize_graph_description(
        {"queries": [{"action": "inspect", "term": "喷雾干燥"}, {"action": "paths", "start": "喷雾干燥"}]}
    )

    runtime_llm = RuntimeLlmConfig(
        online=True,
        mode="custom",
        source="test",
        provider_id="test",
        base_url="http://127.0.0.1:9/v1",
        model="deepseek-v4.1-flash",
        api_key="sk-graph-tool-memory-only",
        context_window=128000,
        input_cost_per_1m=0.15,
        output_cost_per_1m=0.60,
    )

    # Verify prepare_freehand_agent registers both bash and ontology_graph
    probe_agent = prepare_freehand_agent(
        data_dir=data_dir,
        repo_root=repo_root,
        session_dir=sdir,
        runtime_llm=runtime_llm,
        allowed_scopes=scopes,
    )
    assert [t["name"] for t in probe_agent.tools] == ["bash", GRAPH_TOOL_NAME]

    # Script 1 graph batch call -> final grounded answer, and verify SSE + saved output file in log/outputs/
    provider = _ScriptedGraphChatProvider(
        [
            _resp(
                tool_calls=[
                    _graph_tool_call(
                        "call_g1",
                        {
                            "description": "批量检查喷雾干燥节点邻域与到水分的路径",
                            "queries": [
                                {"action": "inspect", "term": "喷雾干燥"},
                                {"action": "paths", "start": "喷雾干燥", "target": "水分"},
                            ],
                        },
                    )
                ],
                in_tok=420,
                out_tok=55,
            ),
            _resp(
                content="经图谱工具查证，[喷雾干燥 · E28ec1092f3] [E28ec1092f3 @ 1.0.0+import.13 | LFPP_1/10.3390/esa3030014]。",
                in_tok=1100,
                cached_tok=400,
                out_tok=65,
            ),
        ]
    )

    frames = list(
        stream_freehand_agent_chat(
            data_dir=data_dir,
            repo_root=repo_root,
            scopes=scopes,
            messages=[{"role": "user", "content": "喷雾干燥的依据与路径是什么？"}],
            runtime_llm=runtime_llm,
            session_id=sid,
            provider_override=provider,
        )
    )
    # Verify OpenAI Chat tool schema included both bash and ontology_graph
    sent_tool_names = [t["function"]["name"] for t in provider.sent_bodies[0]["tools"]]
    assert sent_tool_names == ["bash", GRAPH_TOOL_NAME]

    events = _parse_sse("".join(frames))
    t_start = next(p for k, p in events if k == "tool_start")
    assert t_start["tool"] == GRAPH_TOOL_NAME
    assert t_start["description"] == "批量检查喷雾干燥节点邻域与到水分的路径"
    assert t_start["command"].startswith("ontology_graph batch[2]:")

    t_end = next(p for k, p in events if k == "tool_end")
    assert t_end["tool"] == GRAPH_TOOL_NAME
    assert t_end["exit_code"] == 0
    assert "_saved_output" in t_end["output"]

    # Verify FreeHand full output JSON was persisted to session log/outputs/
    saved_files = list((sdir / "log" / "outputs").glob("*_graph.json"))
    assert len(saved_files) == 1
    persisted_json = json.loads(saved_files[0].read_text(encoding="utf-8"))
    assert persisted_json["ok"] is True
    assert persisted_json["batch_count"] == 2

    metrics_ev = next(p for k, p in events if k == "metrics")
    assert metrics_ev["graph_calls"] == 1
    assert metrics_ev["bash_calls"] == 0
    assert metrics_ev["tool_calls"] == 1
    assert metrics_ev["cached_tokens"] == 400
