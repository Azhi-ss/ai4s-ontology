"""Tests for Ontology Atlas V1.0 (M1–M8) backend engine, Builder single-module lock/G12, and QA module guard/redirect."""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import sqlite3

from fastapi.testclient import TestClient
import pytest

from workbench.actor import ActorContext
from workbench.config import WorkbenchSettings
from workbench.extraction.module_boundary import (
    check_g12_module_boundary,
    render_builder_target_markdown,
)
from workbench.extraction.review_bridge import evaluate_and_review_draft
from workbench.extraction.session_service import process_session_message
from workbench.extraction.session_store import (
    ensure_extraction_session_tables,
    get_extraction_session_dirs,
    get_extraction_session_record,
)
from workbench.governance.atlas_coverage import load_panorama_coverage
from workbench.governance.state_db import get_db_connection, init_sqlite_db
from workbench.governance.store import read_release_bundle
from workbench.main import create_app
from workbench.meta_schema.atlas_v1 import (
    ATLAS_MODULE_IDS,
    classify_bundle_atlas_modules,
)
from workbench.meta_schema.models import EntityType, EvidenceAnchor
from workbench.qa_engine.catalog_builder import build_session_catalog_markdown
from workbench.qa_engine.freehand_adapter import stream_freehand_agent_chat
from workbench.qa_engine.llm_config import RuntimeLlmConfig
from workbench.qa_engine.sandbox import detect_sandbox_status
from workbench.qa_engine.sessions import (
    create_session,
    normalize_scopes,
    scopes_signature,
)

from test_fulltext_qa import _seed_corpus_and_manifests
from test_qa_graph_scope import _parse_sse

REAL_DATA_DIR = Path(
    os.environ.get("ONTOLOGY_REAL_DATA_DIR")
    or str(Path(__file__).resolve().parents[3] / "ai4s-ontology-data")
)
_REDIRECT_BLOCK_RE = re.compile(r"```qa-module-redirect\s*(\{.*?\})\s*```", re.DOTALL)
_CAMEL_RE = re.compile(r"\b[A-Z][a-z]+(?:[A-Z][A-Za-z0-9]+)+\b")


def _extract_redirect_json(text: str) -> dict:
    m = _REDIRECT_BLOCK_RE.search(text)
    assert m is not None, f"Expected ```qa-module-redirect block in:\n{text}"
    return json.loads(m.group(1))


def test_real_legacy_bundles_atlas_v1_classification_and_m5_zero() -> None:
    if not (REAL_DATA_DIR / "registry.json").is_file():
        pytest.skip("Real data directory not mounted")

    cov = load_panorama_coverage(REAL_DATA_DIR)
    assert cov["schema_version"] == "1.0"
    assert cov["architecture_name"] == "Ontology Atlas V1.0"
    assert [m["module_id"] for m in cov["modules"]] == list(ATLAS_MODULE_IDS)

    matrix = cov["mounted_matrix"]
    lfp_overview = next(
        (d for d in cov.get("domains_overview", []) if d.get("domain_id") == "lfp"),
        None,
    )
    lfp_is_legacy_7mod = bool(
        lfp_overview and str(lfp_overview.get("version") or "").startswith("1.0.0+import.")
    )
    expected_m5_mounted = 0
    for did in ("steel", "alu", "lfp"):
        assert did in matrix
        row = matrix[did]
        if did in ("steel", "alu") or lfp_is_legacy_7mod:
            # M5 MUST strictly remain 0 / unbuilt for legacy 7-module bundles
            assert row["M5"] == 0, f"{did} must have M5==0, got {row}"
        else:
            # Rebuilt 8-partition LFP 1.0 bundle mounts M5 ServicePerformance
            assert row["M5"] > 0, f"{did} rebuilt 8-partition bundle must have M5>0, got {row}"
            expected_m5_mounted += 1
        for mid in ("M1", "M2", "M3", "M4", "M6", "M7", "M8"):
            assert row[mid] > 0, f"{did} expected non-empty {mid}, got {row}"

    m5 = next(m for m in cov["modules"] if m["module_id"] == "M5")
    assert m5["mounted_count"] == expected_m5_mounted
    assert m5["is_unbuilt"] is (expected_m5_mounted == 0)
    assert len(m5["cards"]) == expected_m5_mounted

    # Verify unique (domain_id, module_id) coordinate per card & matrix consistency
    seen_coords: set[tuple[str, str]] = set()
    for mod in cov["modules"]:
        assert mod["mounted_count"] == len(mod["cards"])
        assert mod["is_unbuilt"] is (len(mod["cards"]) == 0)
        for card in mod["cards"]:
            coord = (card["domain_id"], card["module_id"])
            assert coord not in seen_coords, f"Duplicate card coordinate {coord}"
            seen_coords.add(coord)
            assert card["term_count"] == matrix[card["domain_id"]][card["module_id"]]
            assert 1 <= len(card["top_terms"]) <= 4


def test_panorama_coverage_and_bundle_api_endpoints() -> None:
    if not (REAL_DATA_DIR / "registry.json").is_file():
        pytest.skip("Real data directory not mounted")

    client = TestClient(create_app(WorkbenchSettings(data_dir=REAL_DATA_DIR)))
    cov_resp = client.get("/api/v1/panorama/coverage")
    assert cov_resp.status_code == 200
    cov = cov_resp.json()
    assert cov["architecture_name"] == "Ontology Atlas V1.0"
    assert cov["mounted_matrix"]["steel"]["M5"] == 0

    b_resp = client.get("/api/v1/domains/steel/bundle?version=0.4")
    assert b_resp.status_code == 200
    bdata = b_resp.json()
    # Keep legacy stage_* intact while exposing atlas_*
    assert "stage_assignments" in bdata and "stage_counts" in bdata
    assert "atlas_module_assignments" in bdata
    assert "atlas_primary_module" in bdata
    assert "atlas_module_counts" in bdata
    assert bdata["atlas_module_counts"]["M5"] == 0
    assert bdata["atlas_module_counts"] == cov["mounted_matrix"]["steel"]
    assert bdata["atlas_primary_module"]["Sample"] == "M7"
    assert "M6" in bdata["atlas_module_assignments"]["Equipment"]


def test_builder_sqlite_migration_legacy_session_and_target_module_lock(tmp_path: Path) -> None:
    data_dir, corpus_dir = _seed_corpus_and_manifests(tmp_path)

    # Simulate legacy DB lacking `target_module_id`, containing pre-seeded `bld_1555f86641d6`
    sqlite_path = init_sqlite_db(data_dir)
    with get_db_connection(sqlite_path) as conn:
        conn.execute(
            """
            CREATE TABLE extraction_sessions (
                session_id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                is_default_title INTEGER NOT NULL DEFAULT 1,
                mode TEXT NOT NULL DEFAULT 'incremental',
                target_locked INTEGER NOT NULL DEFAULT 0,
                domain_id TEXT NOT NULL DEFAULT '',
                domain_name TEXT NOT NULL DEFAULT '',
                baseline_version TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'idle',
                stage TEXT NOT NULL DEFAULT 'idle',
                stage_label TEXT NOT NULL DEFAULT '待输入议题',
                topic_summary TEXT NOT NULL DEFAULT '',
                scope_boundary TEXT NOT NULL DEFAULT '',
                candidate_papers_json TEXT NOT NULL DEFAULT '[]',
                materials_json TEXT NOT NULL DEFAULT '[]',
                private_draft_json TEXT,
                excluded_codes_json TEXT NOT NULL DEFAULT '[]',
                submitted_draft_id TEXT,
                submitted_at TEXT,
                metrics_json TEXT NOT NULL DEFAULT '{}',
                last_error TEXT,
                created_by TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            INSERT INTO extraction_sessions (
                session_id, title, is_default_title, mode, target_locked,
                domain_id, domain_name, baseline_version, created_at, updated_at
            ) VALUES ('bld_1555f86641d6', '皮革冷启动演示', 0, 'cold_start', 1, 'leather', '皮革', '0.0.0', '2026-12-01T00:00:00Z', '2026-12-01T00:00:00Z')
            """
        )

    ensure_extraction_session_tables(data_dir)
    legacy = get_extraction_session_record(data_dir, "bld_1555f86641d6")
    assert legacy["target_module_id"] == ""
    assert legacy["title"] == "皮革冷启动演示"

    # Confirm ALTER TABLE added the column cleanly
    conn_ro = sqlite3.connect(str(sqlite_path))
    cols = {r[1] for r in conn_ro.execute("PRAGMA table_info(extraction_sessions)").fetchall()}
    conn_ro.close()
    assert "target_module_id" in cols

    # Create a locked M2 session via API and check title, patch, and HTTP 409 lock after turn 1
    client = TestClient(create_app(WorkbenchSettings(data_dir=data_dir, corpus_dir=corpus_dir)))
    create_resp = client.post(
        "/api/v1/extraction/sessions",
        json={
            "mode": "incremental",
            "domain_id": "steel",
            "baseline_version": "0.4",
            "target_module_id": "M2",
        },
    )
    assert create_resp.status_code == 201
    sess = create_resp.json()["session"]
    sid = sess["session_id"]
    assert sess["target_module_id"] == "M2"
    assert "[制备与工艺]" in sess["title"]

    # Reject missing, empty, or invalid module id with HTTP 422
    assert client.post(
        "/api/v1/extraction/sessions",
        json={"mode": "incremental", "domain_id": "steel"},
    ).status_code == 422
    assert client.post(
        "/api/v1/extraction/sessions",
        json={"mode": "incremental", "domain_id": "steel", "target_module_id": ""},
    ).status_code == 422
    bad_resp = client.post(
        "/api/v1/extraction/sessions",
        json={"mode": "incremental", "domain_id": "steel", "target_module_id": "M9"},
    )
    assert bad_resp.status_code == 422
    assert client.patch(
        f"/api/v1/extraction/sessions/{sid}", json={"target_module_id": ""}
    ).status_code == 422

    # Patch before first turn succeeds
    p_ok = client.patch(f"/api/v1/extraction/sessions/{sid}", json={"target_module_id": "M2"})
    assert p_ok.status_code == 200

    # Run stub turn to lock target and stage TARGET.md + build M2-compliant draft
    if detect_sandbox_status().available:
        out = process_session_message(
            data_dir=data_dir,
            corpus_dir=corpus_dir,
            repo_root=Path(__file__).resolve().parents[2],
            actor=ActorContext(name="tester", email="tester@example.com"),
            session_id=sid,
            content="直接抽 钢材热处理工艺步骤",
            direct_bypass=True,
            stub_mode=True,
        )
        dirs = get_extraction_session_dirs(data_dir, sid)
        target_md = (dirs["session_dir"] / "TARGET.md").read_text(encoding="utf-8")
        assert "[制备与工艺]" in target_md
        assert "G12_MODULE_BOUNDARY" in target_md
        assert "IOF ManufacturingProcess" in target_md

        # Locked studio ontology.json MUST record metadata.target_module_id = "M2"
        ont_path = dirs["host_vault_dir"] / "approved_studio_bundle" / "ontology.json"
        assert ont_path.is_file()
        ont_data = json.loads(ont_path.read_text(encoding="utf-8"))
        assert ont_data["metadata"]["target_module_id"] == "M2"
        assert out["session"]["target_locked"] is True

        # Trying to change target_module_id after first turn MUST return HTTP 409
        p_locked = client.patch(f"/api/v1/extraction/sessions/{sid}", json={"target_module_id": "M6"})
        assert p_locked.status_code == 409


def test_g12_module_boundary_detection_and_validate_gate(tmp_path: Path) -> None:
    errs, _warns = check_g12_module_boundary(
        {
            "entity_types": [
                {"code": "AnnealingStep", "name": "退火工序", "module": "M2 制备与工艺"},
                {"code": "XrdDiffractometer", "name": "XRD衍射仪", "module": "M2 制备与工艺"},
                {"code": "MeasurementDataset", "name": "观测数据集", "module": "M2 制备与工艺"},
                {"code": "ServiceFailure", "name": "服役失效", "module": "M2 制备与工艺"},
            ],
            "relation_types": [],
            "properties": [],
            "parameter_catalog": [],
        },
        "M2",
    )
    joined = "\n".join(errs)
    assert len(errs) == 3
    assert "XrdDiffractometer" in joined and "M6" in joined
    assert "MeasurementDataset" in joined and "M8" in joined
    assert "ServiceFailure" in joined and "M5" in joined
    assert "AnnealingStep" not in joined

    # End-to-end validate check via `evaluate_and_review_draft`
    data_dir, _ = _seed_corpus_and_manifests(tmp_path)
    ws = tmp_path / "ws"
    (ws / "papers").mkdir(parents=True)
    (ws / "papers" / "E10.md").write_text(
        "# Study\n\n## 物理第1页\n\n[¶1] XRD instrument records raw dataset during annealing.\n",
        encoding="utf-8",
    )
    (ws / "literature-manifest.json").write_text(
        json.dumps(
            {
                "domain_id": "steel",
                "baseline_version": "0.4",
                "generated_at": "2026-12-18T00:00:00Z",
                "summary": {"included": 1},
                "entries": [
                    {
                        "source_id": "E10",
                        "code_number": "E10",
                        "title": "Study",
                        "kind": "research_article",
                        "sha256": "0" * 64,
                        "corpus_rel_path": "corpus/E10.md",
                        "reading_status": "read",
                        "inclusion_status": "included",
                        "readable": True,
                        "parsed_rel_path": "papers/E10.md",
                    }
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (ws / "draft.json").write_text(
        json.dumps(
            {
                "analysis": {"scope": "M2 test", "competency_questions": ["q"], "modeling_decisions": ["d"]},
                "additions": {
                    "entity_types": [
                        {
                            "code": "XrdInstrument",
                            "name": "XRD表征仪器",
                            "definition": "仪器",
                            "parent": None,
                            "module": "M2 制备与工艺",
                        }
                    ],
                    "relation_types": [],
                    "properties": [],
                    "parameter_catalog": [],
                },
                "evidence": [
                    {
                        "code": "XrdInstrument",
                        "source_id": "E10",
                        "quote": "XRD instrument records raw dataset during annealing.",
                        "modeling_reason": "test",
                    }
                ],
                "conflicts": [],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    baseline = read_release_bundle(data_dir, "steel", "0.4")
    res = evaluate_and_review_draft(
        workspace_dir=ws,
        draft_rel_path="draft.json",
        baseline_bundle=baseline,
        topic_prompt="M2 工艺",
        runtime_llm=RuntimeLlmConfig(online=False, mode="offline", source="test"),
        run_llm_review=False,
        target_module_id="M2",
    )
    assert res["overall_approved"] is False
    assert res["stage"] == "module_boundary_gate"
    assert any("G12_MODULE_BOUNDARY" in e for e in res["deterministic_gate"]["errors"])

    t_md = render_builder_target_markdown(
        mode="incremental",
        domain_id="steel",
        domain_name="钢铁",
        baseline_version="0.4",
        target_module_id="M2",
    )
    assert "IOF ManufacturingProcess" in t_md
    assert "G12_MODULE_BOUNDARY" in t_md


def test_qa_scope_module_lock_and_two_layer_catalog_zero_camel_case(tmp_path: Path) -> None:
    data_dir, _ = _seed_corpus_and_manifests(tmp_path)

    # Legacy empty module_id keeps exact {domain_id, version} shape
    assert normalize_scopes([{"domain_id": "steel", "version": "0.4"}]) == [
        {"domain_id": "steel", "version": "0.4"}
    ]
    assert normalize_scopes([{"domain_id": "steel", "version": "0.4", "module_id": "M2"}]) == [
        {"domain_id": "steel", "version": "0.4", "module_id": "M2"}
    ]
    # OW-34: Same (domain_id, version) shares unified material scope signature across M1–M8
    assert scopes_signature([{"domain_id": "steel", "version": "0.4", "module_id": "M2"}]) == (
        scopes_signature([{"domain_id": "steel", "version": "0.4", "module_id": "M6"}])
    )
    assert scopes_signature([{"domain_id": "steel", "version": "0.4"}]) != (
        scopes_signature([{"domain_id": "lfp", "version": "1.0.0"}])
    )

    # Inject forbidden meta terms into steel bundle to verify CATALOG.md stays clean
    bpath = data_dir / "domains" / "steel" / "releases" / "0.4" / "bundle.json"
    raw_b = json.loads(bpath.read_text(encoding="utf-8"))
    raw_b["entity_types"].append(
        EntityType(
            code="EvidenceFragment",
            name="证据片段",
            definition="元模型片段",
            iri="urn:kg:steel:EvidenceFragment",
            module="来源与知识",
            source_note="E10",
            evidence=[EvidenceAnchor(source_id="E10", location="2", quote="summary")],
        ).model_dump(mode="json")
    )
    bpath.write_text(json.dumps(raw_b, ensure_ascii=False, indent=2), encoding="utf-8")

    # Seed one existing steel M2 session for Layer 1 summary
    create_session(
        data_dir,
        scopes=[{"domain_id": "steel", "version": "0.4", "module_id": "M2"}],
        title="钢铁 · M2 制备与工艺",
    )

    catalog = build_session_catalog_markdown(
        data_dir,
        [{"domain_id": "steel", "version": "0.4", "display_name": "钢铁", "module_id": "M2"}],
    )
    assert "八模块职责边界" in catalog
    assert "全平台已建与未建模块覆盖矩阵" in catalog
    assert "同材料已有问答会话摘要" in catalog
    assert "钢铁冶炼" in catalog or "钢铁" in catalog
    for forbidden in (
        "EvidenceFragment",
        "证据片段",
        "来源文档",
        "MaterialBatch",
        "domain-rules.txt",
        "OnticDomain",
        "EpistemicDomain",
        "MethodTool",
        "CognitiveActivity",
        "ObservationData",
    ):
        assert forbidden not in catalog, f"Forbidden token leaked into CATALOG.md: {forbidden}"
    catalog_no_tmpdir = catalog.replace(str(data_dir.resolve()), "<data_dir>").replace(
        str(data_dir), "<data_dir>"
    )
    assert not _CAMEL_RE.search(catalog_no_tmpdir), (
        f"CamelCase leaked into CATALOG.md: {_CAMEL_RE.findall(catalog_no_tmpdir)}"
    )

    # OW-34: QA sessions unify all M1–M8 partitions within a material (`module_id` optional; invalid M9 still 422)
    client = TestClient(create_app(WorkbenchSettings(data_dir=data_dir)))
    r_unified = client.post(
        "/api/v1/agent/sessions",
        json={"scopes": [{"domain_id": "steel", "version": "0.4"}]},
    )
    assert r_unified.status_code == 201
    assert "钢铁" in r_unified.json()["session"]["title"]

    assert client.post(
        "/api/v1/agent/sessions",
        json={"scopes": [{"domain_id": "steel", "version": "0.4", "module_id": ""}]},
    ).status_code == 201
    r_bad = client.post(
        "/api/v1/agent/sessions",
        json={"scopes": [{"domain_id": "steel", "version": "0.4", "module_id": "M9"}]},
    )
    assert r_bad.status_code == 422

    r_ok = client.post(
        "/api/v1/agent/sessions",
        json={"scopes": [{"domain_id": "steel", "version": "0.4", "module_id": "M2"}]},
    )
    assert r_ok.status_code == 201
    sess = r_ok.json()["session"]
    assert client.patch(
        f"/api/v1/agent/sessions/{sess['session_id']}", json={"module_id": ""}
    ).status_code == 200
    assert "钢铁" in sess["title"]
    assert sess["scopes"] == [{"domain_id": "steel", "version": "0.4", "module_id": "M2"}]
    assert sess["module_id"] == "M2"


def test_qa_offline_cross_module_redirect_blocks_web_search(tmp_path: Path) -> None:
    """OW-34: Same-material cross-module questions answer directly across the unified material graph (zero redirect)."""
    if not detect_sandbox_status().available:
        pytest.skip("OS sandbox unavailable")

    data_dir, corpus_dir = _seed_corpus_and_manifests(tmp_path)
    bpath = data_dir / "domains" / "steel" / "releases" / "0.4" / "bundle.json"
    raw_b = json.loads(bpath.read_text(encoding="utf-8"))
    raw_b["entity_types"].extend(
        [
            EntityType(
                code="HotRolling",
                name="热轧",
                definition="钢坯高温轧制成型工艺。",
                iri="urn:kg:steel:HotRolling",
                module="M2 制备与工艺",
                source_note="E10",
                evidence=[EvidenceAnchor(source_id="E10", location="1", quote="summary")],
            ).model_dump(mode="json"),
            EntityType(
                code="XrdInstrument",
                name="XRD衍射仪",
                definition="用于晶体物相表征的仪器。",
                iri="urn:kg:steel:XrdInstrument",
                module="M6 工具与手段",
                source_note="E10",
                evidence=[EvidenceAnchor(source_id="E10", location="1", quote="summary")],
            ).model_dump(mode="json"),
            EntityType(
                code="MetallographicInspection",
                name="金相检验",
                definition="钢材金相组织表征活动。",
                iri="urn:kg:steel:MetallographicInspection",
                module="M7 认知活动",
                source_note="E10",
                evidence=[EvidenceAnchor(source_id="E10", location="1", quote="summary")],
            ).model_dump(mode="json"),
        ]
    )
    bpath.write_text(json.dumps(raw_b, ensure_ascii=False, indent=2), encoding="utf-8")

    _asgn, _pri, counts = classify_bundle_atlas_modules(raw_b)
    assert counts["M5"] == 0 and counts["M6"] >= 1 and counts["M7"] >= 1

    runtime_llm = RuntimeLlmConfig(online=False, mode="offline", source="test")
    # Even when a legacy session scope specifies module_id="M2", M6/M7 questions are answered directly with zero redirect!
    scopes = [{"domain_id": "steel", "version": "0.4", "display_name": "钢铁", "module_id": "M2"}]

    evs_m6 = _parse_sse(
        "".join(
            stream_freehand_agent_chat(
                data_dir=data_dir,
                repo_root=Path(__file__).resolve().parents[2],
                corpus_dir=corpus_dir,
                scopes=scopes,
                messages=[{"role": "user", "content": "钢材热处理后怎么用 XRD衍射仪 和 金相检验 做表征？"}],
                runtime_llm=runtime_llm,
                web_search_enabled=True,
            )
        )
    )
    text_m6 = "".join(p["text"] for e, p in evs_m6 if e == "delta")
    done_m6 = next(p for e, p in evs_m6 if e == "done")
    assert "```qa-module-redirect" not in text_m6
    assert any(s.get("kind") == "馆藏检索" for s in done_m6["trace_steps"])

    evs_m2 = _parse_sse(
        "".join(
            stream_freehand_agent_chat(
                data_dir=data_dir,
                repo_root=Path(__file__).resolve().parents[2],
                corpus_dir=corpus_dir,
                scopes=scopes,
                messages=[{"role": "user", "content": "钢铁热轧工艺参数与加热制度有哪些？"}],
                runtime_llm=runtime_llm,
                web_search_enabled=True,
            )
        )
    )
    text_m2 = "".join(p["text"] for e, p in evs_m2 if e == "delta")
    done_m2 = next(p for e, p in evs_m2 if e == "done")
    assert "```qa-module-redirect" not in text_m2
    assert any(s.get("kind") == "馆藏检索" for s in done_m2["trace_steps"])


def test_declarative_atlas_v1_mapping_json_override(tmp_path: Path) -> None:
    """Optional `domains/<domain_id>/atlas-v1-mapping.json` overrides generic M1-M8 classification."""
    from workbench.governance.atlas_coverage import classify_domain_release_modules
    from workbench.meta_schema.models import OntologyBundle
    from workbench.qa_engine.graph_loader import classify_domain_bundle_readonly

    data_dir = tmp_path / "data"
    ddir = data_dir / "domains" / "custommat"
    ddir.mkdir(parents=True)
    (ddir / "atlas-v1-mapping.json").write_text(
        json.dumps(
            {
                "code_overrides": {"CustomNodeAlpha": ["M4"]},
                "module_map": {"自定义阶段": ["M1"]},
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    bundle = OntologyBundle(
        domain_id="custommat",
        domain_name="自定义材料",
        version="1.0.0",
        sha256="0" * 64,
        entity_types=[
            {
                "code": "CustomNodeAlpha",
                "name": "自定义节点甲",
                "module": "其他",
                "definition": "待归类实体",
            },
            {
                "code": "CustomNodeBeta",
                "name": "自定义节点乙",
                "module": "自定义阶段",
                "definition": "待归类实体",
            },
        ],
    )
    gov_map, _, _ = classify_domain_release_modules(data_dir, "custommat", bundle)
    qa_map, _, _ = classify_domain_bundle_readonly(data_dir, "custommat", bundle)
    assert gov_map == qa_map
    assert gov_map["CustomNodeAlpha"] == ["M4"]
    assert gov_map["CustomNodeBeta"] == ["M1"]


def test_normalize_module_id_nospace_cjk_and_safe_guards() -> None:
    """P2: normalize_module_id accepts no-space CJK forms while never matching M10 / MCP."""
    from workbench.meta_schema.atlas_v1 import normalize_module_id

    assert normalize_module_id("M1 成分与配方") == "M1"
    assert normalize_module_id("M1成分与配方") == "M1"
    assert normalize_module_id("M2·制备与工艺") == "M2"
    assert normalize_module_id("M3多尺度结构") == "M3"
    assert normalize_module_id("服役表现") == "M5"
    assert normalize_module_id("M10") is None
    assert normalize_module_id("M10螺栓") is None
    assert normalize_module_id("MCP") is None
    assert normalize_module_id("M42高速钢") is None
