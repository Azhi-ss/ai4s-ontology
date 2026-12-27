"""End-to-end offline tests for Blurt H-0014 (OW-33 ~ OW-37):
- OW-33: Flexible multi-module selection (1..8, C-PSPP + Epistemic, 8-of-8) & multi-module G12 boundary
- OW-37: Unified material incremental fusion (existing material + unbuilt M5 or M1+M2+M5 loads full baseline & enforces G13 T-Box stability)
- OW-34: Domain-wide QA without single-module lock or same-material cross-module refusal/redirect (incl. LFP '一烧')
- OW-35 & OW-36: Material World Model 8-partition maturity, cross-partition edges, and per-module expert sign-off in Review & Release
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from workbench.actor import ActorContext
from workbench.main import create_app
from workbench.config import WorkbenchSettings
from workbench.extraction.module_boundary import (
    check_g12_module_boundary,
    render_builder_target_markdown,
)
from workbench.extraction.session_store import get_extraction_session_dirs
from workbench.extraction.tbox_fusion_guard import check_g13_tbox_fusion_stability
from workbench.governance.git_repo import ensure_data_git_repo
from workbench.governance.snapshot_store import write_domain_meta, write_release_snapshot
from workbench.governance.state_db import init_sqlite_db
from workbench.governance.store import sync_registry_for_domain
from workbench.meta_schema.atlas_v1 import ATLAS_MODULE_IDS
from workbench.meta_schema.converter import export_kg_ontology_1
from workbench.meta_schema.models import (
    EntityType,
    EvidenceAnchor,
    LiteratureAlignmentManifest,
    LiteratureManifestEntry,
    OntologyBundle,
    ParameterDef,
    RelationType,
    SourceRecord,
)
from workbench.qa_engine.catalog_builder import build_session_catalog_markdown
from workbench.qa_engine.module_guard import detect_out_of_module_redirect
from workbench.qa_engine.qa_contract_guard import check_qa_turn_contract


def _seed_world_model_repo(tmp_path: Path) -> Path:
    """Seed temp data repo with `steel` (M1+M2+M3+M6 mounted, M5 unbuilt) and `lfp` (M2+M6 + 一烧 literature)."""
    data_dir = tmp_path / "data"
    actor = ActorContext(name="tester", email="tester@example.com")
    ensure_data_git_repo(data_dir, actor)
    init_sqlite_db(data_dir)

    # 1. Steel unified baseline (M1, M2, M3, M6 mounted; M5 deliberately unbuilt; cross-module edges M1->M2->M3, M6->M3)
    steel_bundle = OntologyBundle(
        domain_id="steel",
        domain_name="钢铁",
        version="0.4",
        sha256="a" * 64,
        root_code="SteelMaterialRoot",
        entity_types=[
            EntityType(
                code="SteelMaterialRoot",
                name="钢铁材料实体",
                definition="钢铁领域顶层材料实体骨架类。",
                iri="urn:kg:steel:SteelMaterialRoot",
                module="M1 成分与配方",
                source_note="S0",
            ),
            EntityType(
                code="AlloyComposition",
                name="合金化学成分",
                definition="钢种牌号对应的合金元素配比。",
                parent="SteelMaterialRoot",
                iri="urn:kg:steel:AlloyComposition",
                module="M1 成分与配方",
                source_note="E01",
                evidence=[EvidenceAnchor(source_id="E01", location="1 ¶1", quote="Steel alloy composition determines phase stability.")],
            ),
            EntityType(
                code="HotRollingProcess",
                name="热轧工艺",
                definition="钢坯经加热与粗精轧变形的制备工序。",
                iri="urn:kg:steel:HotRollingProcess",
                module="M2 制备与工艺",
                source_note="E01",
                evidence=[EvidenceAnchor(source_id="E01", location="1 ¶2", quote="Hot rolling refines austenite grain size.")],
            ),
            EntityType(
                code="AusteniteMicrostructure",
                name="奥氏体显微组织",
                definition="高温热轧态奥氏体晶粒多尺度组织。",
                iri="urn:kg:steel:AusteniteMicrostructure",
                module="M3 多尺度结构",
                source_note="E01",
                evidence=[EvidenceAnchor(source_id="E01", location="1 ¶3", quote="Austenite microstructure evolves during cooling.")],
            ),
            EntityType(
                code="XrdDiffractometer",
                name="XRD衍射仪",
                definition="用于测定钢材晶体物相的衍射分析仪器。",
                iri="urn:kg:steel:XrdDiffractometer",
                module="M6 工具与手段",
                source_note="E01",
                evidence=[EvidenceAnchor(source_id="E01", location="1 ¶4", quote="XRD diffractometer measures retained austenite.")],
            ),
        ],
        relation_types=[
            RelationType(
                code="processedBy",
                name="经由制备工艺",
                definition="连接材料成分配方与热轧制备工艺的跨分区语义关系。",
                source=["AlloyComposition"],
                target=["HotRollingProcess"],
                iri="urn:kg:steel:processedBy",
                module="M2 制备与工艺",
            ),
            RelationType(
                code="formsMicrostructure",
                name="形成显微组织",
                definition="制备工艺形成目标多尺度组织。",
                source=["HotRollingProcess"],
                target=["AusteniteMicrostructure"],
                iri="urn:kg:steel:formsMicrostructure",
                module="M3 多尺度结构",
            ),
            RelationType(
                code="characterizesStructure",
                name="表征显微组织",
                definition="认知观测仪器对客观多尺度结构进行表征。",
                source=["XrdDiffractometer"],
                target=["AusteniteMicrostructure"],
                iri="urn:kg:steel:characterizesStructure",
                module="M6 工具与手段",
            ),
        ],
        properties=[],
        parameter_catalog=[
            ParameterDef(
                code="FinishingTemperature",
                name="终轧温度",
                definition="精轧末道次钢板出口温度。",
                units=["°C"],
                owners=["HotRollingProcess"],
                iri="urn:kg:steel:FinishingTemperature",
                module="M2 制备与工艺",
            )
        ],
        sources=[SourceRecord(id="E01", name="Steel Process Handbook", kind="paper")],
        domain_rules="Steel unified domain rules.",
    )
    write_release_snapshot(
        data_dir,
        "steel",
        "0.4",
        steel_bundle,
        export_kg_ontology_1(steel_bundle),
        steel_bundle.domain_rules,
        "<html></html>",
        {"version": "0.4"},
    )
    write_domain_meta(
        data_dir,
        "steel",
        {"id": "steel", "display_name": "钢铁", "owner": "tester", "head_version": "0.4"},
    )
    sync_registry_for_domain(
        data_dir=data_dir, domain_id="steel", display_name="钢铁", owner="tester", head_version="0.4"
    )
    steel_parsed = data_dir / "domains" / "steel" / "parsed"
    steel_parsed.mkdir(parents=True, exist_ok=True)
    steel_md = (
        "# Steel Process Handbook\n\n## 1. Rolling\n\n"
        "[¶1] Steel alloy composition determines phase stability.\n"
        "[¶2] Hot rolling refines austenite grain size.\n"
        "[¶3] Austenite microstructure evolves during cooling.\n"
        "[¶4] XRD diffractometer measures retained austenite.\n"
    )
    (steel_parsed / "E01.md").write_text(steel_md, encoding="utf-8")
    steel_mf = LiteratureAlignmentManifest(
        domain_id="steel",
        baseline_version="0.4",
        generated_at="2026-01-01T00:00:00+00:00",
        summary={"included": 1, "excluded_pending_review": 0, "unaligned": 0, "unreadable_scan": 0},
        entries=[
            LiteratureManifestEntry(
                source_id="E01",
                code_number="E01",
                inclusion_status="included",
                sha256=hashlib.sha256(steel_md.encode("utf-8")).hexdigest(),
                corpus_rel_path="domains/steel/parsed/E01.md",
                parsed_rel_path="domains/steel/parsed/E01.md",
                title="Steel Process Handbook",
                kind="handbook",
                reading_status="parsed",
                readable=True,
            )
        ],
    )
    (data_dir / "domains" / "steel" / "literature-manifest.json").write_text(
        json.dumps(steel_mf.model_dump(mode="json"), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    # 2. LFP domain with both M2 (一烧) and M6 (XRD仪器) + fulltext mentioning 一烧
    lfp_bundle = OntologyBundle(
        domain_id="lfp",
        domain_name="磷酸铁锂（LFP）",
        version="1.0.0",
        sha256="b" * 64,
        root_code="LfpProcessRoot",
        entity_types=[
            EntityType(
                code="LfpProcessRoot",
                name="磷酸铁锂制备工序",
                definition="磷酸铁锂正极材料制备总工序。",
                iri="urn:kg:lfp:LfpProcessRoot",
                module="M2 制备与工艺",
                source_note="L01",
            ),
            EntityType(
                code="SingleStepSintering",
                name="一烧工艺",
                definition="磷酸铁锂前驱体经一次高温成相烧结直接制备成品粉体的单次烧结工艺路线。",
                parent="LfpProcessRoot",
                iri="urn:kg:lfp:SingleStepSintering",
                module="M2 制备与工艺",
                source_note="L01",
                evidence=[
                    EvidenceAnchor(
                        source_id="L01",
                        location="物理第2页 ¶1",
                        quote="磷酸铁锂一烧是指前驱体经喷雾干燥后在惰性气氛辊道窑内一次性完成高温还原成相与碳包覆的烧结工艺。",
                    )
                ],
            ),
            EntityType(
                code="LfpXrdTool",
                name="LFP物相衍射仪",
                definition="用于检测磷酸铁锂橄榄石晶相纯度的衍射仪器。",
                iri="urn:kg:lfp:LfpXrdTool",
                module="M6 工具与手段",
                source_note="L01",
                evidence=[
                    EvidenceAnchor(
                        source_id="L01",
                        location="物理第2页 ¶2",
                        quote="采用X射线衍射仪检验磷酸铁锂橄榄石相纯度与杂相含量。",
                    )
                ],
            ),
        ],
        relation_types=[],
        properties=[],
        parameter_catalog=[],
        sources=[SourceRecord(id="L01", name="磷酸铁锂烧结工艺手册", kind="paper")],
        domain_rules="LFP unified domain rules.",
    )
    write_release_snapshot(
        data_dir,
        "lfp",
        "1.0.0",
        lfp_bundle,
        export_kg_ontology_1(lfp_bundle),
        lfp_bundle.domain_rules,
        "<html></html>",
        {"version": "1.0.0"},
    )
    write_domain_meta(
        data_dir,
        "lfp",
        {"id": "lfp", "display_name": "磷酸铁锂（LFP）", "owner": "tester", "head_version": "1.0.0"},
    )
    sync_registry_for_domain(
        data_dir=data_dir, domain_id="lfp", display_name="磷酸铁锂（LFP）", owner="tester", head_version="1.0.0"
    )
    lfp_parsed = data_dir / "domains" / "lfp" / "parsed"
    lfp_parsed.mkdir(parents=True, exist_ok=True)
    lfp_md = (
        "# 磷酸铁锂烧结工艺手册\n\n## 物理第2页\n\n"
        "[¶1] 磷酸铁锂一烧是指前驱体经喷雾干燥后在惰性气氛辊道窑内一次性完成高温还原成相与碳包覆的烧结工艺。\n"
        "[¶2] 采用X射线衍射仪检验磷酸铁锂橄榄石相纯度与杂相含量。\n"
    )
    (lfp_parsed / "L01.md").write_text(lfp_md, encoding="utf-8")
    lfp_mf = LiteratureAlignmentManifest(
        domain_id="lfp",
        baseline_version="1.0.0",
        generated_at="2026-01-01T00:00:00+00:00",
        summary={"included": 1, "excluded_pending_review": 0, "unaligned": 0, "unreadable_scan": 0},
        entries=[
            LiteratureManifestEntry(
                source_id="L01",
                code_number="L01",
                inclusion_status="included",
                sha256=hashlib.sha256(lfp_md.encode("utf-8")).hexdigest(),
                corpus_rel_path="domains/lfp/parsed/L01.md",
                parsed_rel_path="domains/lfp/parsed/L01.md",
                title="磷酸铁锂烧结工艺手册",
                kind="handbook",
                reading_status="parsed",
                readable=True,
            )
        ],
    )
    (data_dir / "domains" / "lfp" / "literature-manifest.json").write_text(
        json.dumps(lfp_mf.model_dump(mode="json"), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return data_dir


def test_ow33_builder_flexible_multimodule_1_to_8_and_g12_boundary(tmp_path: Path) -> None:
    """OW-33: New material supports 1..8 flexible module selection (incl. C-PSPP + Epistemic & 8-of-8) and multi-module G12."""
    data_dir = _seed_world_model_repo(tmp_path)
    client = TestClient(create_app(WorkbenchSettings(data_dir=data_dir)))

    # 1. Cold-start 钙钛矿 with ALL 8 modules selected (8 of 8)
    resp_all8 = client.post(
        "/api/v1/extraction/sessions",
        json={
            "mode": "cold_start",
            "domain_name": "钙钛矿",
            "target_module_ids": list(ATLAS_MODULE_IDS),
        },
    )
    assert resp_all8.status_code == 201, resp_all8.text
    sess_all8 = resp_all8.json()["session"]
    assert sess_all8["target_module_ids"] == list(ATLAS_MODULE_IDS)
    assert sess_all8["target_module_id"] == "M1"
    assert "全8模块" in sess_all8["title"]

    # 2. Cold-start 固态电池 with cross-domain subset (Ontic M1+M2+M3 + Epistemic M6)
    resp_mix = client.post(
        "/api/v1/extraction/sessions",
        json={
            "mode": "cold_start",
            "domain_name": "固态电池",
            "target_module_ids": ["M6", "M1", "M2", "M3"],
        },
    )
    assert resp_mix.status_code == 201
    sess_mix = resp_mix.json()["session"]
    assert sess_mix["target_module_ids"] == ["M1", "M2", "M3", "M6"]

    # Patch before lock to expand to M5 as well
    resp_patch = client.patch(
        f"/api/v1/extraction/sessions/{sess_mix['session_id']}",
        json={"target_module_ids": ["M1", "M2", "M3", "M5", "M6"]},
    )
    assert resp_patch.status_code == 200
    assert resp_patch.json()["session"]["target_module_ids"] == ["M1", "M2", "M3", "M5", "M6"]

    # Empty module list or invalid module id rejected with 422
    assert client.post(
        "/api/v1/extraction/sessions",
        json={"mode": "cold_start", "domain_name": "陶瓷", "target_module_ids": []},
    ).status_code == 422
    assert client.post(
        "/api/v1/extraction/sessions",
        json={"mode": "cold_start", "domain_name": "陶瓷", "target_module_ids": ["M2", "M9"]},
    ).status_code == 422

    # 3. G12 multi-module boundary check: allows selected modules & cross-module edges, blocks unselected modules only
    multi_additions: dict[str, Any] = {
        "entity_types": [
            {"code": "PerovskitePrecursor", "name": "钙钛矿前驱体", "module": "M1 成分与配方"},
            {"code": "SpinCoating", "name": "旋涂成膜工艺", "module": "M2 制备与工艺"},
            {"code": "XrdAnalyzer", "name": "XRD衍射仪", "module": "M6 工具与手段"},
        ],
        "relation_types": [
            {
                "code": "coatedIntoFilm",
                "name": "旋涂形成薄膜",
                "source": ["PerovskitePrecursor"],
                "target": ["SpinCoating"],
                "module": "M2 制备与工艺",
            }
        ],
    }
    errs_allowed, _ = check_g12_module_boundary(multi_additions, target_module_ids=["M1", "M2", "M6"])
    assert errs_allowed == []

    # When M6 is NOT selected, XrdAnalyzer IS caught by G12
    errs_blocked, _ = check_g12_module_boundary(multi_additions, target_module_ids=["M1", "M2"])
    assert any("XrdAnalyzer" in e and "M6" in e for e in errs_blocked)

    # When all 8 modules are selected, zero G12 blocks
    errs_all8, _ = check_g12_module_boundary(multi_additions, target_module_ids=list(ATLAS_MODULE_IDS))
    assert errs_all8 == []


def test_ow37_existing_material_incremental_fusion_and_tbox_stability(tmp_path: Path, monkeypatch) -> None:
    """OW-37: Expanding an existing material (even unbuilt M5 or mixed M1+M2+M5) uses incremental fusion on the full unified baseline and protects T-Box."""
    data_dir = _seed_world_model_repo(tmp_path)
    monkeypatch.setenv("ONTOLOGY_LLM_OFFLINE", "1")
    client = TestClient(create_app(WorkbenchSettings(data_dir=data_dir)))

    # 1. Existing material `steel` expanding unbuilt M5 + existing M1 + M2 -> incremental fusion mode!
    r_inc = client.post(
        "/api/v1/extraction/sessions",
        json={
            "mode": "incremental",
            "domain_id": "steel",
            "baseline_version": "0.4",
            "target_module_ids": ["M1", "M2", "M5"],
        },
    )
    assert r_inc.status_code == 201, r_inc.text
    sess = r_inc.json()["session"]
    sid = sess["session_id"]
    assert sess["mode"] == "incremental"
    assert sess["baseline_version"] == "0.4"
    assert sess["target_module_ids"] == ["M1", "M2", "M5"]

    # 2. TARGET.md explicitly encodes unified incremental fusion & G13 T-Box stability
    target_md = render_builder_target_markdown(
        mode="incremental",
        domain_id="steel",
        domain_name="钢铁",
        baseline_version="0.4",
        target_module_ids=["M1", "M2", "M5"],
    )
    assert "统一大图增量融合" in target_md
    assert "G13_TBOX_STABILITY" in target_md
    assert "M5 服役表现" in target_md

    # 3. Running a turn stages the FULL unified `steel` baseline (including unselected M3 & M6!)
    from workbench.qa_engine.sandbox import detect_sandbox_status

    if detect_sandbox_status().available:
        r_turn = client.post(
            f"/api/v1/extraction/sessions/{sid}/messages",
            json={"content": "围绕钢铁服役表现与热轧工艺先检索候选论文", "stub_mode": True},
        )
        assert r_turn.status_code == 200, r_turn.text
        dirs = get_extraction_session_dirs(data_dir, sid)
        staged_baseline = json.loads((dirs["session_dir"] / "baseline" / "ontology.json").read_text(encoding="utf-8"))
        staged_codes = {e["code"] for e in staged_baseline["entity_types"]}
        # All pre-existing partitions (M1, M2, M3, M6) MUST be preserved in staged baseline!
        assert {"SteelMaterialRoot", "AlloyComposition", "HotRollingProcess", "AusteniteMicrostructure", "XrdDiffractometer"} <= staged_codes

    # 4. G13 T-Box stability gate blocks deleting core T-Box root or unselected M6 node, allows adding M5 subclass
    from workbench.governance.store import read_release_bundle

    baseline = read_release_bundle(data_dir, "steel", "0.4")
    bad_del_errs, _ = check_g13_tbox_fusion_stability(
        baseline_bundle=baseline,
        additions={"entity_types": []},
        deprecate_codes=["SteelMaterialRoot"],
        target_module_ids=["M1", "M2", "M5"],
    )
    assert any("G13_TBOX_STABILITY" in e and "SteelMaterialRoot" in e for e in bad_del_errs)

    bad_unselected_errs, _ = check_g13_tbox_fusion_stability(
        baseline_bundle=baseline,
        additions={"entity_types": []},
        explicit_deletes=["XrdDiffractometer"],
        target_module_ids=["M1", "M2", "M5"],
    )
    assert any("G13_TBOX_STABILITY" in e and "XrdDiffractometer" in e for e in bad_unselected_errs)

    ok_add_errs, _ = check_g13_tbox_fusion_stability(
        baseline_bundle=baseline,
        additions={
            "entity_types": [
                {
                    "code": "MarineCorrosionFatigue",
                    "name": "海洋腐蚀疲劳失效",
                    "parent": "SteelMaterialRoot",
                    "module": "M5 服役表现",
                }
            ]
        },
        target_module_ids=["M1", "M2", "M5"],
    )
    assert ok_add_errs == []


def test_ow34_qa_domain_wide_unification_lfp_yishao_no_redirect(tmp_path: Path, monkeypatch) -> None:
    """OW-34: QA opens material-wide without module_id; even legacy M6 sessions answer LFP '一烧' directly with zero redirect."""
    data_dir = _seed_world_model_repo(tmp_path)
    monkeypatch.setenv("ONTOLOGY_LLM_OFFLINE", "1")
    client = TestClient(create_app(WorkbenchSettings(data_dir=data_dir)))

    # 1. Create QA session with domain_id only (no module_id!) -> 201
    r_sess = client.post("/api/v1/agent/sessions", json={"scopes": [{"domain_id": "lfp"}]})
    assert r_sess.status_code == 201, r_sess.text
    sess = r_sess.json()["session"]
    assert sess["domain_id"] == "lfp"
    assert sess["module_id"] == ""

    # 2. Even if a legacy scope carries `module_id="M6"`, CATALOG.md includes ALL LFP literature & M2 '一烧工艺'
    legacy_m6_scopes = [
        {"domain_id": "lfp", "version": "1.0.0", "display_name": "磷酸铁锂（LFP）", "module_id": "M6"}
    ]
    cat_md = build_session_catalog_markdown(data_dir, legacy_m6_scopes)
    assert "磷酸铁锂烧结工艺手册" in cat_md
    assert "一烧工艺" in cat_md
    assert "全域打通" in cat_md

    # 3. `detect_out_of_module_redirect` ALWAYS returns None for same-material questions
    assert detect_out_of_module_redirect(data_dir, legacy_m6_scopes, "磷酸铁锂一烧是什么意思") is None

    # 4. Contract guard forbids `qa-module-redirect` blocks on same material
    sdir = tmp_path / "qa_sdir"
    sdir.mkdir()
    (sdir / "citations.json").write_text("[]", encoding="utf-8")
    bad_redir = (
        "请切换到制备与工艺。\n"
        '```qa-module-redirect\n{"domain_id":"lfp","target_module_id":"M2","target_status":"mounted"}\n```'
    )
    issues = check_qa_turn_contract(
        answer_text=bad_redir, citations=[], scopes=legacy_m6_scopes, data_dir=data_dir, session_dir=sdir
    )
    assert any("same_domain_redirect_forbidden" in x for x in issues)

    # 5. Live offline SSE turn on LFP (even with legacy module_id='M6') answers '一烧工艺' directly with zero redirect!
    from workbench.qa_engine.sandbox import detect_sandbox_status

    if detect_sandbox_status().available:
        r_chat = client.post(
            "/api/v1/agent/chat",
            json={
                "scopes": [{"domain_id": "lfp", "version": "1.0.0", "module_id": "M6"}],
                "messages": [{"role": "user", "content": "磷酸铁锂一烧工艺是什么意思？"}],
                "force_offline": True,
            },
        )
        assert r_chat.status_code == 200, r_chat.text
        body = r_chat.text
        assert "```qa-module-redirect" not in body
        assert "一烧工艺" in body


def test_ow35_ow36_world_model_coverage_and_per_module_expert_review(tmp_path: Path) -> None:
    """OW-35 & OW-36: Panorama/Atlas expose unified material World Model stats + cross-partition edges; Releases support per-module expert sign-off."""
    data_dir = _seed_world_model_repo(tmp_path)
    client = TestClient(create_app(WorkbenchSettings(data_dir=data_dir)))

    # 1. Panorama coverage includes `domains_overview` with unified 8-partition stats & cross-module edges
    cov = client.get("/api/v1/panorama/coverage").json()
    assert "domains_overview" in cov
    steel_ov = next(d for d in cov["domains_overview"] if d["domain_id"] == "steel")
    assert steel_ov["mounted_module_count"] == 4  # M1, M2, M3, M6
    assert steel_ov["total_modules"] == 8
    assert steel_ov["cross_module_edge_count"] == 3  # M1->M2, M2->M3, M6->M3
    m5_row = next(m for m in steel_ov["modules"] if m["module_id"] == "M5")
    assert m5_row["status"] == "unbuilt" and m5_row["term_count"] == 0

    # 2. Bundle endpoint returns `module_maturity` & `cross_module_edge_count`
    b_res = client.get("/api/v1/domains/steel/bundle?version=0.4").json()
    assert b_res["cross_module_edge_count"] == 3
    assert len(b_res["module_maturity"]) == 8

    # 3. Import a multi-module incremental draft touching M2 & M5, then sign off M2 as process expert!
    imp = client.post(
        "/api/v1/domains/steel/drafts/import-json",
        json={
            "title": "钢铁 M2 工艺精化 + M5 服役扩展草稿",
            "baseline_version": "0.4",
            "draft_label": "V0.5",
            "import_mode": "subgraph_upsert",
            "upserts": {
                "entity_types": [
                    {
                        "code": "ControlledCoolingStage",
                        "name": "控冷工艺段",
                        "definition": "热轧后层流控制冷却工艺阶段。",
                        "parent": "HotRollingProcess",
                        "module": "M2 制备与工艺",
                        "evidence": [
                            {
                                "source_id": "E01",
                                "location": "1 ¶2",
                                "quote": "Hot rolling refines austenite grain size.",
                                "modeling_reason": "补充控冷工艺段",
                            }
                        ],
                    },
                    {
                        "code": "CreepServiceDegradation",
                        "name": "高温服役蠕变衰减",
                        "definition": "钢材在长期高温服役工况下的蠕变强度衰减现象。",
                        "parent": "SteelMaterialRoot",
                        "module": "M5 服役表现",
                        "evidence": [
                            {
                                "source_id": "E01",
                                "location": "1 ¶3",
                                "quote": "Austenite microstructure evolves during cooling.",
                                "modeling_reason": "增量扩展 M5 服役表现分区",
                            }
                        ],
                    },
                ],
                "relation_types": [],
                "properties": [],
                "parameter_catalog": [],
            },
            "deprecate": [],
            "explicit_deletes": [],
            "sources": [],
        },
    )
    assert imp.status_code == 201, imp.text
    draft_id = imp.json()["draft"]["draft_id"]

    det = client.get(f"/api/v1/domains/steel/drafts/{draft_id}").json()
    assert det["code_to_module"]["ControlledCoolingStage"] == "M2"
    assert det["code_to_module"]["CreepServiceDegradation"] == "M5"
    m2_sum = next(m for m in det["module_summary"] if m["module_id"] == "M2")
    m5_sum = next(m for m in det["module_summary"] if m["module_id"] == "M5")
    assert m2_sum["added_count"] == 1 and m2_sum["review_status"] == "pending"
    assert m5_sum["added_count"] == 1 and m5_sum["review_status"] == "pending"

    # Process expert signs off ONLY M2; M5 remains pending!
    rev = client.patch(
        f"/api/v1/domains/steel/drafts/{draft_id}/module-reviews/M2",
        json={"status": "approved", "comment": "产线工艺专家已核验控冷工艺段"},
    )
    assert rev.status_code == 200, rev.text
    rev_det = rev.json()
    m2_after = next(m for m in rev_det["module_summary"] if m["module_id"] == "M2")
    m5_after = next(m for m in rev_det["module_summary"] if m["module_id"] == "M5")
    assert m2_after["review_status"] == "approved"
    assert m2_after["maturity_label"] == "专家已审定"
    assert m5_after["review_status"] == "pending"
