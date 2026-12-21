"""Regression tests for walkthrough batch fixes (Findings 1, 2c/d, 5B, 6, 7, 8A/C, 10B/C, Bonus 13)."""

from __future__ import annotations

import json
from pathlib import Path
import threading
import time

from fastapi.testclient import TestClient

from workbench.api import governance_routes
from workbench.extraction import sandbox_cli
from workbench.extraction.academic_fetcher import fetch_academic_fulltext
from workbench.extraction.academic_search import (
    _annotate_manifest_status,
    build_offline_stub_search_results,
)
from workbench.main import create_app
from workbench.config import WorkbenchSettings
from workbench.meta_schema.html_template_assets import OFFLINE_ATLAS_CSS, OFFLINE_ATLAS_JS
from workbench.meta_schema.models import (
    EntityType,
    LiteratureAlignmentManifest,
    LiteratureManifestEntry,
    OntologyBundle,
    PropertyDef,
    RelationType,
)
from workbench.qa_engine import freehand_adapter
from workbench.qa_engine.citation_verifier import _verify_web_item
from workbench.qa_engine.freehand_adapter import stream_freehand_agent_chat
from workbench.qa_engine.freehand_runtime import agent as fh_agent
from workbench.qa_engine.freehand_runtime import providers as fh_providers
from workbench.qa_engine.graph_explorer import find_relation_paths, search_tbox
from workbench.qa_engine.literature_reader import read_included_paper
from workbench.qa_engine.llm_config import RuntimeLlmConfig
from workbench.qa_engine.module_guard import detect_out_of_module_redirect
from workbench.qa_engine.offline_bash import plan_offline_queries
from workbench.qa_engine.qa_cancel_registry import (
    attach_active_qa_agent,
    finalize_aborted_qa_turn,
    register_active_qa_turn,
    request_cancel_qa_session,
    unregister_active_qa_turn,
)
from workbench.qa_engine.sessions import (
    acquire_qa_session_turn_lock,
    create_session,
    get_session,
    release_qa_session_turn_lock,
)
from workbench.qa_engine.web_search_bridge import search_general_web


def _sample_steel_bundle() -> OntologyBundle:
    return OntologyBundle(
        domain_id="steel",
        domain_name="钢铁",
        version="0.4",
        sha256="a" * 64,
        root_code="Workpiece",
        entity_types=[
            EntityType(code="Workpiece", name="加工工件", definition="待加工钢材工件", module="M1"),
            EntityType(code="Batching", name="配料", definition="原料配比工序", module="M2"),
            EntityType(code="Sanding", name="砂磨", definition="湿法砂磨工序", module="M2"),
            EntityType(code="SprayDry", name="喷雾干燥", definition="造粒干燥工序", module="M2"),
            EntityType(code="ProcessStep", name="工艺步骤", definition="抽象工序基类", module="M2"),
            EntityType(code="Sintering", name="高温烧结", definition="烧结固相反应", parent="ProcessStep", module="M2"),
        ],
        relation_types=[
            RelationType(
                code="precedes",
                name="先于",
                definition="前序步骤先于后序步骤",
                source=["Batching", "Sanding", "SprayDry"],
                target=["Sanding", "SprayDry", "Sintering"],
            ),
            RelationType(
                code="follows",
                name="后于",
                definition="后序步骤后于前序步骤",
                source=["SprayDry"],
                target=["ProcessStep"],
            ),
        ],
        properties=[
            PropertyDef(
                code="upperbound",
                name="upperbound",
                definition="通用上界属性，描述加工工件数值上限",
                owners=["Workpiece"],
                datatype="xsd:decimal",
            ),
            PropertyDef(
                code="lowerbound",
                name="lowerbound",
                definition="通用下界属性，描述加工工件数值下限",
                owners=["Workpiece"],
                datatype="xsd:decimal",
            ),
        ],
    )


def _sample_manifest() -> LiteratureAlignmentManifest:
    return LiteratureAlignmentManifest(
        domain_id="steel",
        baseline_version="0.4",
        generated_at="2026-12-20T00:00:00+00:00",
        entries=[
            LiteratureManifestEntry(
                source_id="STEEL_A02",
                code_number="A02",
                doi="10.3390/ma19112236",
                inclusion_status="included",
                sha256="b" * 64,
                corpus_rel_path="raw/steel_a02.pdf",
                pdf_rel_path="raw/steel_a02.pdf",
                parsed_rel_path="parsed/steel_a02.md",
                title="Composition Design and Property Investigation of Mold Fluxes for the Continuous Casting of Rare-Earth Weathering Steel",
                kind="research_article",
                reading_status="parsed",
                readable=True,
            )
        ],
    )


def _write_domain_fixture(data_dir: Path) -> None:
    dom_dir = data_dir / "domains" / "steel"
    rel_dir = dom_dir / "releases" / "0.4"
    rel_dir.mkdir(parents=True, exist_ok=True)
    bundle = _sample_steel_bundle()
    (rel_dir / "bundle.json").write_text(
        bundle.model_dump_json(indent=2), encoding="utf-8"
    )
    (dom_dir / "domain.json").write_text(
        json.dumps(
            {
                "id": "steel",
                "display_name": "钢铁",
                "owner": "dp",
                "head_version": "0.4",
                "release_versions": ["0.4"],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )


def test_finding_1_offline_stubs_and_web_citation_tamper_guard() -> None:
    stub = build_offline_stub_search_results("钢铁烧结温度", manifest=_sample_manifest())
    ranked = stub.get("candidates") or stub.get("results") or []
    assert len(ranked) >= 2
    for cand in ranked[:2]:
        assert cand.get("doi") is None
        assert "10.3390/ma19214515" not in str(cand.get("oa_pdf_url") or "")
        assert "offline-stub.invalid" in str(cand.get("oa_pdf_url") or "")
        assert "离线模拟占位" in str(cand.get("title") or "")

    web_hits = search_general_web("钢铁烧结", stub_mode=True)
    assert web_hits
    assert all("offline-stub.invalid" in str(h.get("url") or "") for h in web_hits)
    assert all("wikipedia.org" not in str(h.get("url") or "") for h in web_hits)

    recorded = {
        "https://example.org/paper-1": {
            "url": "https://example.org/paper-1",
            "title": "Authentic Paper Title",
            "source_label": "Example Journal",
            "doi": "10.1000/real-doi",
            "year": 2025,
            "snippet": "Sintering occurs between 1200 and 1300 C in controlled air.",
        }
    }
    tampered = {
        "ref": 1,
        "url": "https://example.org/paper-1",
        "title": "Fake Hijacked Title",
        "source_label": "Forged Source",
        "doi": "10.9999/fake-doi",
        "year": 1999,
        "snippet": "Fabricated claim not present in recorded snippet.",
    }
    verified = _verify_web_item(
        tampered,
        ref_num=1,
        web_search_enabled=True,
        recorded_web_urls=recorded,
    )
    assert verified is not None
    assert verified["title"] == "Authentic Paper Title"
    assert verified["source_label"] == "Example Journal"
    assert verified["doi"] == "10.1000/real-doi"
    assert verified["year"] == 2025
    assert verified["snippet"] == recorded["https://example.org/paper-1"]["snippet"]

    empty_recorded = {
        "https://example.org/empty-meta": {
            "url": "https://example.org/empty-meta",
            "title": "",
            "source_label": "",
            "doi": None,
            "year": None,
            "snippet": "",
        }
    }
    tampered_empty = {
        "ref": 2,
        "url": "https://example.org/empty-meta",
        "title": "Injected Title",
        "source_label": "Injected Label",
        "doi": "10.9999/injected",
        "year": 1999,
        "snippet": "Injected snippet text",
    }
    verified_empty = _verify_web_item(
        tampered_empty,
        ref_num=2,
        web_search_enabled=True,
        recorded_web_urls=empty_recorded,
    )
    assert verified_empty is not None
    assert verified_empty["title"] == "https://example.org/empty-meta"
    assert verified_empty["source_label"] == "example.org"
    assert verified_empty["doi"] is None
    assert verified_empty["year"] is None
    assert verified_empty["snippet"] == ""


def test_finding_2c_search_tbox_ranks_entity_above_generic_bound_attributes(tmp_path: Path) -> None:
    bundle = _sample_steel_bundle()
    hits = search_tbox(tmp_path / "missing.sqlite3", bundle, "加工工件", limit=5)
    assert hits
    assert hits[0]["code"] == "Workpiece"
    assert hits[0]["kind"] == "entity"


def test_finding_2d_bare_page_source_summary_never_highlights_header(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    corpus_dir = tmp_path / "corpus"
    corpus_dir.mkdir(parents=True, exist_ok=True)
    _write_domain_fixture(data_dir)
    parsed_path = data_dir / "domains" / "steel" / "parsed" / "steel_a02.md"
    parsed_path.parent.mkdir(parents=True, exist_ok=True)
    parsed_path.write_text(
        "<!-- page: 1 -->\n\n# Intro\n\nPage one body text.\n\n"
        "<!-- page: 2 -->\n\nM.-h. Park et al. Journal Header\n\n"
        "Actual experimental paragraph on page two discussing steel.\n",
        encoding="utf-8",
    )
    manifest = _sample_manifest()
    (data_dir / "domains" / "steel" / "literature-manifest.json").write_text(
        manifest.model_dump_json(indent=2), encoding="utf-8"
    )

    detail = read_included_paper(
        data_dir=data_dir,
        domain_id="steel",
        source_id="STEEL_A02",
        location="2",
        quote="",
        quote_kind="source_summary",
        corpus_dir=corpus_dir,
    )
    assert detail["page_summary_only"] is True
    assert detail["target_block_index"] is None
    assert detail["matched_location"] == "物理第2页"
    assert all(not b.get("is_target") for b in detail["blocks"])


def test_finding_5b_offline_html_template_syncs_selection_on_filter() -> None:
    assert ":root" in OFFLINE_ATLAS_CSS
    assert "function syncSelectionToFiltered()" in OFFLINE_ATLAS_JS
    assert "state.selectedCode = null;" in OFFLINE_ATLAS_JS
    assert "applyFilterChange()" in OFFLINE_ATLAS_JS
    assert "当前筛选条件下无匹配词项" in OFFLINE_ATLAS_JS


def test_finding_6_paths_prioritize_forward_process_and_multi_pair_plan(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    _write_domain_fixture(data_dir)
    bundle = _sample_steel_bundle()
    paths = find_relation_paths(bundle, "SprayDry", "Sintering", max_hops=3)
    assert paths
    first_rels = [e["relation_code"] for e in paths[0]["edges"]]
    assert "precedes" in first_rels
    assert not any(r.startswith("reverse:") for r in first_rels)

    cmds = plan_offline_queries(
        data_dir,
        "steel",
        "0.4",
        "从配料、砂磨、喷雾干燥到高温烧结，各工序如何衔接？",
    )
    path_cmds = [cmd for cmd, _desc in cmds if "query paths" in cmd]
    assert len(path_cmds) >= 2


def test_finding_7_domain_candidate_backfills_real_manifest_title(monkeypatch) -> None:
    manifest = _sample_manifest()
    stub = build_offline_stub_search_results("稀土耐候钢保护渣", manifest=manifest)
    ranked = stub.get("candidates") or stub.get("results") or []
    domain_cands = [c for c in ranked if c.get("already_in_manifest")]
    assert domain_cands
    assert "Mold Fluxes" in str(domain_cands[0]["title"])
    assert "Baseline Corpus Reference" not in str(domain_cands[0]["title"])

    annotated = [
        {
            "title": "Existing Domain Baseline Corpus Reference Paper",
            "doi": "10.3390/ma19112236",
            "source_kind": "domain",
        }
    ]
    _annotate_manifest_status(annotated, manifest, None)
    assert "Mold Fluxes" in annotated[0]["title"]

    monkeypatch.setattr(
        sandbox_cli,
        "_load_manifest_by_sid",
        lambda: {
            "STEEL_A02": {
                "title": manifest.entries[0].title,
                "doi": manifest.entries[0].doi,
            }
        },
    )
    raw_cand = sandbox_cli._raw_hit_to_candidate(
        {
            "title": "Existing Domain Baseline Corpus Reference Paper",
            "doi": "10.3390/ma19112236",
            "already_in_manifest": True,
            "manifest_inclusion_status": "included",
            "manifest_source_id": "STEEL_A02",
            "sources_hit": ["domain"],
        },
        "稀土耐候钢",
    )
    assert "Mold Fluxes" in raw_cand["title"]


def test_finding_8a_8c_gap_module_id_and_cascade_close_proposal(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    corpus_dir = tmp_path / "corpus"
    corpus_dir.mkdir(parents=True, exist_ok=True)
    _write_domain_fixture(data_dir)

    settings = WorkbenchSettings(
        data_dir=data_dir,
        corpus_dir=corpus_dir,
        repo_root=Path(__file__).resolve().parents[2],
    )
    client = TestClient(create_app(settings))

    g_res = client.post(
        "/api/v1/domains/steel/gaps",
        json={"summary": "缺少 M3 微观组织锚点", "module_id": "M3"},
    )
    assert g_res.status_code == 201
    gap_id = g_res.json()["gap"]["gap_id"]
    assert g_res.json()["gap"]["module_id"] == "M3"

    filtered = client.get("/api/v1/domains/steel/gaps?module_id=M3")
    assert filtered.status_code == 200
    assert any(g["gap_id"] == gap_id for g in filtered.json()["gaps"])

    p_res = client.post(
        "/api/v1/domains/steel/proposals",
        json={
            "gap_id": gap_id,
            "module_id": "M3",
            "title": "补全 M3 微观组织",
            "rationale": "核实晶相定义",
        },
    )
    assert p_res.status_code == 201
    prop_id = p_res.json()["proposal"]["proposal_id"]
    assert p_res.json()["proposal"]["module_id"] == "M3"

    blocked = client.patch(
        f"/api/v1/domains/steel/gaps/{gap_id}",
        json={"confirmation_state": "dismissed"},
    )
    assert blocked.status_code == 409
    assert blocked.json()["detail"]["code"] == "linked_proposal_active"

    ok = client.patch(
        f"/api/v1/domains/steel/gaps/{gap_id}",
        json={"confirmation_state": "dismissed", "cascade_close_proposal": True},
    )
    assert ok.status_code == 200
    assert ok.json()["gap"]["confirmation_state"] == "dismissed"

    props_after = client.get("/api/v1/domains/steel/proposals").json()["proposals"]
    linked = next(p for p in props_after if p["proposal_id"] == prop_id)
    assert linked["status"] == "rejected"


def test_finding_10b_10c_cancel_registry_and_aborted_turn_persistence(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    corpus_dir = tmp_path / "corpus"
    data_dir.mkdir(parents=True, exist_ok=True)
    corpus_dir.mkdir(parents=True, exist_ok=True)
    scopes = [{"domain_id": "steel", "version": "0.4", "module_id": "M2"}]
    sess = create_session(data_dir, scopes=scopes, session_id="chat_cancel_test1")
    sid = sess["session_id"]

    cancel_ev = threading.Event()
    called = {"cancel": False}

    class _FakeAgent:
        def cancel(self) -> None:
            called["cancel"] = True

    register_active_qa_turn(data_dir, sid, cancel_ev)
    attach_active_qa_agent(data_dir, sid, cancel_ev, _FakeAgent())

    settings = WorkbenchSettings(
        data_dir=data_dir,
        corpus_dir=corpus_dir,
        repo_root=Path(__file__).resolve().parents[2],
    )
    client = TestClient(create_app(settings))
    resp = client.post(f"/api/v1/agent/sessions/{sid}/cancel")
    assert resp.status_code == 200
    assert resp.json() == {"cancelled": True, "session_id": sid}
    assert cancel_ev.is_set() is True
    assert called["cancel"] is True
    unregister_active_qa_turn(data_dir, sid, cancel_ev)
    assert request_cancel_qa_session(data_dir, sid) is False

    rt = RuntimeLlmConfig(
        online=False,
        mode="offline",
        source="test",
        model="stub",
        base_url=None,
        api_key=None,
    )
    ab_text, _ = finalize_aborted_qa_turn(
        data_dir=data_dir,
        session_id=sid,
        persisted_scopes=scopes,
        user_text="被停止的追问",
        submit_text="被停止的追问",
        emitted_chunks=["半截输出"],
        tool_steps=[{"id": "t1", "tool": "bash", "status": "running", "command": "rg x"}],
        trace_steps=[{"step": 1, "kind": "馆藏检索", "command_summary": "rg x", "duration_ms": 0, "library_hits": []}],
        active_tool={"id": "t1", "tool": "bash", "command": "rg x", "t0": time.monotonic(), "completed": False},
        runtime_llm=rt,
        started=time.monotonic(),
        turn_num=1,
        web_search_enabled=True,
        persist=True,
    )
    assert "本轮知识问答已停止生成。" in ab_text
    loaded = get_session(data_dir, sid)
    assert len(loaded["messages"]) == 2
    assert loaded["messages"][1]["mode"] == "aborted"
    assert loaded["messages"][1]["tools"][0]["status"] == "aborted"


def test_bonus_13_unbuilt_same_module_redirects_before_web_stub(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    _write_domain_fixture(data_dir)
    scopes = [{"domain_id": "steel", "display_name": "钢铁", "version": "0.4", "module_id": "M5"}]

    redirect = detect_out_of_module_redirect(
        data_dir,
        scopes,
        "钢材在海洋大气服役下的疲劳失效寿命怎么评估？",
    )
    assert redirect is not None
    assert redirect["same_module_unbuilt"] is True
    assert redirect["target_module_id"] == "M5"
    assert redirect["target_status"] == "unbuilt"

    bypass = detect_out_of_module_redirect(
        data_dir,
        scopes,
        "[仅检索外部参考资料] 钢材在海洋大气服役下的疲劳失效寿命怎么评估？",
    )
    assert bypass is None


def test_academic_fetcher_stub_fallback_doi_has_no_fake_doi(tmp_path: Path) -> None:
    ws_dir = tmp_path / "ws"
    ws_dir.mkdir(parents=True, exist_ok=True)
    res = fetch_academic_fulltext(
        workspace_dir=ws_dir,
        domain_id="steel",
        baseline_version="0.4",
        pmcid="PMC1234567",
        doi=None,
        stub_mode=True,
    )
    assert res["ok"] is True
    assert res["doi"] is None
    assert "stub.2026.0101" not in json.dumps(res, ensure_ascii=False)


def test_cascade_dismiss_gap_failure_rolls_back_proposal(tmp_path: Path, monkeypatch) -> None:
    data_dir = tmp_path / "data"
    corpus_dir = tmp_path / "corpus"
    corpus_dir.mkdir(parents=True, exist_ok=True)
    _write_domain_fixture(data_dir)

    settings = WorkbenchSettings(
        data_dir=data_dir,
        corpus_dir=corpus_dir,
        repo_root=Path(__file__).resolve().parents[2],
    )
    client = TestClient(create_app(settings), raise_server_exceptions=False)

    g_res = client.post(
        "/api/v1/domains/steel/gaps",
        json={"summary": "回滚回归测试缺口", "module_id": "M3"},
    )
    assert g_res.status_code == 201
    gap_id = g_res.json()["gap"]["gap_id"]

    p_res = client.post(
        "/api/v1/domains/steel/proposals",
        json={
            "gap_id": gap_id,
            "module_id": "M3",
            "title": "关联待回滚提案",
            "rationale": "验证第二步写失败会回滚",
        },
    )
    assert p_res.status_code == 201
    prop_id = p_res.json()["proposal"]["proposal_id"]
    orig_comment = p_res.json()["proposal"]["review_comment"]
    assert p_res.json()["proposal"]["status"] == "open"
    assert orig_comment == ""

    def _boom(*_args, **_kwargs):
        raise RuntimeError("simulated upsert_gap_state failure")

    monkeypatch.setattr(governance_routes, "upsert_gap_state", _boom)

    failed = client.patch(
        f"/api/v1/domains/steel/gaps/{gap_id}",
        json={"confirmation_state": "dismissed", "cascade_close_proposal": True},
    )
    assert failed.status_code == 500

    props = client.get("/api/v1/domains/steel/proposals").json()["proposals"]
    linked = next(p for p in props if p["proposal_id"] == prop_id)
    assert linked["status"] == "open"
    assert linked["review_comment"] == orig_comment

    gaps = client.get("/api/v1/domains/steel/gaps").json()["gaps"]
    gap_row = next(g for g in gaps if g["gap_id"] == gap_id)
    assert gap_row["confirmation_state"] == "linked_proposal"


def test_stream_freehand_agent_chat_cancel_and_disconnect_release_turn_lock(
    tmp_path: Path, monkeypatch
) -> None:
    data_dir = tmp_path / "data"
    corpus_dir = tmp_path / "corpus"
    corpus_dir.mkdir(parents=True, exist_ok=True)
    _write_domain_fixture(data_dir)
    repo_root = Path(__file__).resolve().parents[2]
    scopes = [{"domain_id": "steel", "display_name": "钢铁", "version": "0.4", "module_id": "M2"}]
    runtime_llm = RuntimeLlmConfig(
        online=True,
        mode="custom",
        source="test",
        model="test-cancel-model",
        base_url="http://127.0.0.1:9",
        api_key="test-key",
    )

    class _BlockingCancelChatProvider(fh_providers.Chat):
        def __init__(self) -> None:
            self.entered = threading.Event()

        def send(self, agent, token, kind):
            agent._on_stream("response.output_text.delta", {"delta": "正在检索烧结工艺..."})
            self.entered.set()
            agent._cancel.wait(timeout=5.0)
            raise fh_agent.Cancelled()

    # Sub-case A: explicit /cancel mid-stream persists aborted turn once and releases turn_lock
    sess_a = create_session(data_dir, scopes=scopes, session_id="chat_cancel_integ_a")
    sid_a = sess_a["session_id"]
    prov_a = _BlockingCancelChatProvider()
    frames_a: list[str] = []
    errors_a: list[BaseException] = []

    def _consume_a() -> None:
        tid = acquire_qa_session_turn_lock(data_dir, sid_a)
        try:
            for chunk in stream_freehand_agent_chat(
                data_dir=data_dir,
                repo_root=repo_root,
                corpus_dir=corpus_dir,
                scopes=scopes,
                messages=[{"role": "user", "content": "烧结温度控制范围是多少？"}],
                runtime_llm=runtime_llm,
                session_id=sid_a,
                web_search_enabled=False,
                provider_override=prov_a,
            ):
                frames_a.append(chunk)
        except BaseException as exc:  # noqa: BLE001
            errors_a.append(exc)
        finally:
            release_qa_session_turn_lock(data_dir, sid_a, tid)

    consumer = threading.Thread(target=_consume_a, daemon=True)
    consumer.start()
    assert prov_a.entered.wait(timeout=3.0)
    assert request_cancel_qa_session(data_dir, sid_a) is True
    consumer.join(timeout=5.0)
    assert not consumer.is_alive()
    assert not errors_a
    joined_a = "".join(frames_a)
    assert '"mode": "aborted"' in joined_a
    loaded_a = get_session(data_dir, sid_a)
    assert len(loaded_a["messages"]) == 2
    assert loaded_a["messages"][1]["mode"] == "aborted"
    assert "正在检索烧结工艺..." in loaded_a["messages"][1]["content"]
    reacq_a = acquire_qa_session_turn_lock(data_dir, sid_a)
    release_qa_session_turn_lock(data_dir, sid_a, reacq_a)

    # Sub-case B: GeneratorExit + finalize persistence error must not mask close or leak turn_lock
    sess_b = create_session(data_dir, scopes=scopes, session_id="chat_cancel_integ_b")
    sid_b = sess_b["session_id"]
    prov_b = _BlockingCancelChatProvider()

    def _guarded_b():
        tid = acquire_qa_session_turn_lock(data_dir, sid_b)
        try:
            yield from stream_freehand_agent_chat(
                data_dir=data_dir,
                repo_root=repo_root,
                corpus_dir=corpus_dir,
                scopes=scopes,
                messages=[{"role": "user", "content": "断连测试追问"}],
                runtime_llm=runtime_llm,
                session_id=sid_b,
                web_search_enabled=False,
                provider_override=prov_b,
            )
        finally:
            release_qa_session_turn_lock(data_dir, sid_b, tid)

    gen_b = _guarded_b()
    saw_delta_b = False
    for frame in gen_b:
        if "event: delta" in frame:
            saw_delta_b = True
            break
    assert saw_delta_b and prov_b.entered.is_set()

    def _fail_persist(**_kwargs):
        raise RuntimeError("disk write failed")

    monkeypatch.setattr(freehand_adapter, "finalize_aborted_qa_turn", _fail_persist)
    gen_b.close()
    reacq_b = acquire_qa_session_turn_lock(data_dir, sid_b)
    release_qa_session_turn_lock(data_dir, sid_b, reacq_b)
