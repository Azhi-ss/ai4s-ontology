"""Tests for explicit FreeHand `ontology_graph` Function Calling tool, batching, disk output, and scope isolation."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from workbench.governance.maturity_gaps import extract_factual_gaps
from workbench.governance.state_db import ActorContext, upsert_gap_state
from workbench.governance.store import (
    domain_dir,
    list_gap_states,
    read_release_bundle,
    read_stage_mapping,
)
from workbench.qa_engine.freehand_adapter import (
    prepare_freehand_agent,
    stream_freehand_agent_chat,
)
from workbench.qa_engine.graph_tool import (
    GRAPH_TOOL_NAME,
    OntologyGraphExecutor,
    ontology_graph_tool_spec,
    synthesize_graph_description,
)
from workbench.qa_engine.llm_config import RuntimeLlmConfig
from workbench.qa_engine.offline_bash import extract_cited_codes_with_hints
from workbench.qa_engine.sessions import create_session, get_session_dir

from test_freehand_vendor import _ScriptedChatProvider, _chat_resp, _parse_sse
from test_qa_graph_scope import _setup_multi_domain_repo


def _graph_tool_call(call_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": call_id,
        "type": "function",
        "function": {
            "name": GRAPH_TOOL_NAME,
            "arguments": json.dumps(payload, ensure_ascii=False),
        },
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
    # Default overview hides modeling-only diagnostics; include_modeling=True exposes them
    assert "unowned_parameters" not in ov["graphs"][0]["counts"]
    ov_mod, rc_ovm = ex.execute(
        {"action": "overview", "include_modeling": True, "description": "查看带建模诊断的图谱概览"}
    )
    assert rc_ovm == 0 and "unowned_parameters" in ov_mod["graphs"][0]["counts"]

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

    # A version without an explicit domain must not be silently ignored in favor of all locked scopes.
    bad_global_ver, rc_global_ver = ex.execute(
        {"action": "overview", "version": "1.0.0+import.14", "description": "尝试越权读取全局版本"}
    )
    assert rc_global_ver == 1 and bad_global_ver["ok"] is False
    assert "越权查询被拒绝" in bad_global_ver["error"]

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
    moisture = next(i for i in inspected_items if i["code"] == "moisture")
    assert spray["ancestors"]
    # Default domain mode omits internal modeling noise across entities and parameters
    assert "asserted_relations" not in spray
    assert "inherited_schema_relations" not in spray
    assert "layer" not in spray
    assert "owners" not in moisture
    # Opt-in include_modeling=True exposes full schema/governance diagnostics + propagated stages
    spray_modeling = batch_res["results"][1]
    assert "inherited_schema_relations" in spray_modeling
    assert "audit_status" in spray_modeling
    assert "process" in spray_modeling["stages"]
    assert batch_res["results"][2]["paths"]
    assert batch_res["results"][3]["total_relations"] >= 1
    assert "rules_text" in batch_res["results"][5]


def test_ontology_graph_empty_allowed_scopes_fails_closed(tmp_path: Path) -> None:
    data_dir = _setup_multi_domain_repo(tmp_path)
    ex = OntologyGraphExecutor(data_dir=data_dir, allowed_scopes=[])

    for payload in (
        {"action": "overview", "description": "空锁定范围概览"},
        {"action": "search", "query": "喷雾干燥", "description": "空锁定范围检索"},
        {"action": "inspect", "domain": "lfp", "term": "喷雾干燥", "description": "空锁定范围查看词项"},
    ):
        res, rc = ex.execute(payload)
        assert rc == 1
        assert res["ok"] is False
        assert "越权查询被拒绝" in res["error"]


def test_ontology_graph_multi_scope_relations_gaps_and_rules(tmp_path: Path) -> None:
    data_dir = _setup_multi_domain_repo(tmp_path)
    locked = [
        {"domain_id": "lfp", "version": "1.0.0+import.13"},
        {"domain_id": "steel", "version": "0.4"},
    ]
    ex = OntologyGraphExecutor(data_dir=data_dir, allowed_scopes=locked)

    for action in ("relations", "gaps", "rules"):
        res, rc = ex.execute({"action": action, "description": f"跨锁定范围查询 {action}"})
        assert rc == 0 and res["ok"] is True
        assert [s["domain_id"] for s in res["scopes"]] == ["lfp", "steel"]


def test_ontology_graph_gaps_parity_with_governance_and_owner_registered_sqlite(tmp_path: Path) -> None:
    data_dir = _setup_multi_domain_repo(tmp_path)
    actor = ActorContext(name="test-owner", email="owner@example.com")

    # Register an owner gap and confirm an existing candidate gap in SQLite
    upsert_gap_state(
        data_dir=data_dir,
        domain_id="lfp",
        gap_id="owner:lfp:process:spray_nozzle",
        updates={
            "gap_type": "owner_registered",
            "stage": "process",
            "target_name": "喷嘴雾化压力",
            "summary": "喷嘴雾化压力窗口缺失",
            "evidence_detail": "需补充离心雾化与二流体喷嘴的压力范围指标",
            "confirmation_state": "owner_confirmed",
        },
        actor=actor,
    )
    bundle = read_release_bundle(data_dir, "lfp", "1.0.0+import.13")
    spec = read_stage_mapping(data_dir, "lfp")
    gov_before = extract_factual_gaps(
        domain_dir(data_dir, "lfp"), bundle, spec, list_gap_states(data_dir, "lfp")
    )
    cand_gap = next(g for g in gov_before if g.target_code == "Ecandidate01")
    upsert_gap_state(
        data_dir=data_dir,
        domain_id="lfp",
        gap_id=cand_gap.gap_id,
        updates={
            "gap_type": cand_gap.gap_type,
            "stage": cand_gap.stage,
            "target_code": cand_gap.target_code,
            "target_name": cand_gap.target_name,
            "summary": cand_gap.summary,
            "confirmation_state": "owner_confirmed",
        },
        actor=actor,
    )

    expected_gaps = extract_factual_gaps(
        domain_dir(data_dir, "lfp"), bundle, spec, list_gap_states(data_dir, "lfp")
    )
    ex = OntologyGraphExecutor(
        data_dir=data_dir,
        allowed_scopes=[{"domain_id": "lfp", "version": "1.0.0+import.13"}],
    )
    res, rc = ex.execute({"action": "gaps", "domain": "lfp", "description": "核查 LFP 缺口列表"})
    assert rc == 0 and res["ok"] is True
    assert res["total_gaps"] == len(expected_gaps)
    assert [g["gap_id"] for g in res["gaps"]] == [g.gap_id for g in expected_gaps]

    by_id = {g["gap_id"]: g for g in res["gaps"]}
    assert by_id["owner:lfp:process:spray_nozzle"]["gap_type"] == "owner_registered"
    assert by_id[cand_gap.gap_id]["confirmation_state"] == "owner_confirmed"
    assert any(g["gap_type"] == "historical_unconfirmed" for g in res["gaps"])
    # S0 public semantic skeleton entities must NEVER be falsely reported as missing-evidence gaps
    flagged_codes = {g.get("target_code") for g in res["gaps"]}
    for skeleton_code in ("E3792dae1dc", "E43b6c32fad", "E1554a82299"):
        assert skeleton_code not in flagged_codes

    # Verify relation & parameter stage propagation when include_modeling=True
    rel_det, rc_rel = ex.execute(
        {
            "action": "inspect",
            "domain": "lfp",
            "term": "implementsStep",
            "include_modeling": True,
            "description": "检查关系环节传播",
        }
    )
    assert rc_rel == 0 and "process" in rel_det["stages"]
    param_det, rc_param = ex.execute(
        {
            "action": "inspect",
            "domain": "lfp",
            "term": "moisture",
            "include_modeling": True,
            "description": "检查参数环节传播",
        }
    )
    assert rc_param == 0 and "characterize" in param_det["stages"]


def test_ontology_graph_samples_provenance_and_unmatched_node_code_none(tmp_path: Path) -> None:
    data_dir = _setup_multi_domain_repo(tmp_path)
    sample_file = data_dir / "domains" / "lfp" / "history-audits" / "正文到图谱真实样例.json"
    sample_file.write_text(
        json.dumps(
            {
                "samples": [
                    {
                        "doi": "10.3390/esa3030014",
                        "location": "§2.1",
                        "quote": "Precursor slurry X is spray dried into LFP granules.",
                        "triples": [["喷雾干燥", "处理物料", "未建档前驱体浆料X"]],
                        "parameters": ["moisture"],
                    }
                ]
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    ex = OntologyGraphExecutor(
        data_dir=data_dir,
        allowed_scopes=[{"domain_id": "lfp", "version": "1.0.0+import.13"}],
    )
    smp_res, rc_smp = ex.execute({"action": "samples", "domain": "lfp", "term": "喷雾干燥"})
    assert rc_smp == 0 and smp_res["ok"] is True
    assert smp_res["source_kind"] == "literature_extraction_sample"
    assert smp_res["samples"][0]["source_kind"] == "literature_extraction_sample"
    assert "非发布版正式连边" in smp_res["samples"][0]["provenance_note"]

    path_res, rc_path = ex.execute({"action": "paths", "domain": "lfp", "start": "喷雾干燥"})
    assert rc_path == 0 and path_res["ok"] is True
    sample_paths = [
        p for p in path_res["paths"] if p.get("source_kind") == "literature_extraction_sample"
    ]
    assert len(sample_paths) == 1
    sp0 = sample_paths[0]
    assert "非发布版正式连边" in sp0["provenance_note"]
    nodes_by_name = {n["name"]: n["code"] for n in sp0["nodes"]}
    assert nodes_by_name["喷雾干燥"] == "E28ec1092f3"
    assert nodes_by_name["未建档前驱体浆料X"] is None


def test_extract_cited_codes_with_hints_from_graph_tool_search_and_combined_chip() -> None:
    search_trace = json.dumps(
        {
            "ok": True,
            "action": "search",
            "query": "干燥",
            "total_hits": 2,
            "hits": [
                {"code": "S_BOF", "name": "转炉炼钢", "domain_id": "steel", "version": "0.4"},
                {
                    "code": "E28ec1092f3",
                    "name": "喷雾干燥",
                    "domain_id": "lfp",
                    "version": "1.0.0+import.13",
                },
            ],
        },
        ensure_ascii=False,
    )
    answer = (
        "喷雾干燥工序见 [喷雾干燥 · E28ec1092f3 @ 1.0.0+import.13 | LFPP_1/10.3390/esa3030014]，"
        "对比钢铁工序 [转炉炼钢 · S_BOF]。"
    )
    codes, hints = extract_cited_codes_with_hints(answer, [search_trace])
    assert codes == ["E28ec1092f3", "S_BOF"]
    assert ("lfp", "1.0.0+import.13") in hints["E28ec1092f3"]
    assert ("", "1.0.0+import.13") in hints["E28ec1092f3"]
    assert ("steel", "0.4") in hints["S_BOF"]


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
    provider = _ScriptedChatProvider(
        [
            _chat_resp(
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
                input_tokens=420,
                output_tokens=55,
            ),
            _chat_resp(
                content="经图谱工具查证，[喷雾干燥 · E28ec1092f3 @ 1.0.0+import.13 | LFPP_1/10.3390/esa3030014]。",
                input_tokens=1100,
                cached_tokens=400,
                output_tokens=65,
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

    # Verify FreeHand full output JSON was persisted to agent.out_path(k) (log/outputs/t001_c1.txt)
    saved_files = list((sdir / "log" / "outputs").glob("t*_c*.txt"))
    assert len(saved_files) == 1
    assert saved_files[0].name == "t001_c1.txt"
    inline_payload = json.loads(t_end["output"].splitlines()[0])
    assert inline_payload["_saved_output"] == "log/outputs/t001_c1.txt"
    persisted_json = json.loads(saved_files[0].read_text(encoding="utf-8"))
    assert persisted_json["ok"] is True
    assert persisted_json["batch_count"] == 2

    cites_ev = next(p for k, p in events if k == "citations")
    assert any(c["code"] == "E28ec1092f3" for c in cites_ev["citations"])

    metrics_ev = next(p for k, p in events if k == "metrics")
    assert metrics_ev["graph_calls"] == 1
    assert metrics_ev["bash_calls"] == 0
    assert metrics_ev["tool_calls"] == 1
    assert metrics_ev["cached_tokens"] == 400


def test_evidence_annotations_overlay_in_graph_tool_citations_and_cli_gaps(
    tmp_path: Path, capsys: Any
) -> None:
    from workbench.cli import main as cli_main
    from workbench.governance.store import write_evidence_annotations
    from workbench.qa_engine.offline_bash import load_bundle_citations

    data_dir = _setup_multi_domain_repo(tmp_path)
    actor = ActorContext(name="test-owner", email="owner@example.com")
    upsert_gap_state(
        data_dir=data_dir,
        domain_id="steel",
        gap_id="owner:steel:quality:inclusion",
        updates={
            "gap_type": "owner_registered",
            "stage": "quality",
            "target_name": "夹杂物评级",
            "summary": "需补充非金属夹杂物显微评级标准",
            "confirmation_state": "owner_confirmed",
        },
        actor=actor,
    )

    # Overlay derived `source_summary` annotation onto `steel@0.4` MaterialBatch without altering bundle.json
    write_evidence_annotations(
        data_dir,
        "steel",
        "0.4",
        {
            "domain_id": "steel",
            "version": "0.4",
            "anchors": [
                {
                    "term_code": "MaterialBatch",
                    "term_kind": "entity",
                    "anchor_index": 0,
                    "source_id": "E10",
                    "location": "§2.1",
                    "resolved_location": "§2.1 炉批定义",
                    "quote": "A MaterialBatch tracks steel heat lot traceability.",
                    "modeling_reason": "支撑炉次到钢卷批次追溯",
                    "quote_kind": "source_summary",
                    "verification_status": "summary_not_verbatim",
                }
            ],
        },
    )

    ex = OntologyGraphExecutor(
        data_dir=data_dir,
        allowed_scopes=[{"domain_id": "steel", "version": "0.4"}],
    )
    insp, rc_i = ex.execute(
        {"action": "inspect", "domain": "steel", "term": "MaterialBatch", "description": "核查钢铁材料批次证据标记"}
    )
    assert rc_i == 0 and insp["ok"] is True
    assert insp["evidence"][0]["quote_kind"] == "source_summary"
    assert insp["evidence"][0]["location"] == "§2.1 炉批定义"
    assert insp["evidence"][0]["modeling_reason"] == "支撑炉次到钢卷批次追溯"

    sr, rc_s = ex.execute(
        {"action": "search", "domain": "steel", "query": "材料批次", "description": "检索材料批次"}
    )
    assert rc_s == 0 and sr["hits"][0]["evidence"][0]["quote_kind"] == "source_summary"

    # offline_bash citation extractor must also apply evidence-annotations and propagate `quote_kind`
    cites = load_bundle_citations(
        data_dir,
        ["MaterialBatch"],
        scopes=[{"domain_id": "steel", "version": "0.4"}],
    )
    assert len(cites) == 1
    assert cites[0]["quote_kind"] == "source_summary"
    assert cites[0]["location"] == "§2.1 炉批定义"

    # `cli query gaps` must match `ontology_graph(action="gaps")` including SQLite `owner_registered` gaps
    gaps_tool, rc_g = ex.execute(
        {"action": "gaps", "domain": "steel", "full": True, "description": "核查钢铁缺口"}
    )
    assert rc_g == 0
    assert any(
        g["gap_type"] == "in_graph_missing_anchor" and g["target_code"] == "MaterialBatch"
        for g in gaps_tool["gaps"]
    )
    assert any(g["gap_id"] == "owner:steel:quality:inclusion" for g in gaps_tool["gaps"])

    rc_cli = cli_main(
        ["query", "gaps", "--domain", "steel", "--full", "--data-dir", str(data_dir)]
    )
    assert rc_cli == 0
    cli_out = json.loads(capsys.readouterr().out)
    assert cli_out["total_gaps"] == gaps_tool["total_gaps"]
    assert {g["gap_id"] for g in cli_out["gaps"]} == {g["gap_id"] for g in gaps_tool["gaps"]}
