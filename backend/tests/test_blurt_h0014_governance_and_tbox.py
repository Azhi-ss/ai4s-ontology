"""Regression tests for Blurt H-0014 blind-review fixes: P1-1 auth, P1-2 G13 4-group blocking, P1-3/P1-4/P2-2 version-isolated maturity & sidecar, and P2-1 sandbox_cli --target-modules."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from test_blurt_h0014_world_model_fusion import _seed_world_model_repo
from workbench.actor import ActorContext
from workbench.config import WorkbenchSettings
from workbench.extraction import sandbox_cli
from workbench.extraction.review_bridge import ExtractionLoopbackBridge, evaluate_and_review_draft
from workbench.extraction.session_service import submit_session_draft
from workbench.extraction.session_store import (
    create_extraction_session_record,
    get_extraction_session_dirs,
    update_extraction_session_record,
)
from workbench.extraction.tbox_fusion_guard import check_g13_tbox_fusion_stability
from workbench.governance.module_review import (
    ensure_module_review_table,
    release_module_maturity_path,
)
from workbench.governance.release_service import GateBlockedError
from workbench.governance.state_db import get_db_connection, init_sqlite_db
from workbench.governance.store import read_release_bundle
from workbench.main import create_app
from workbench.meta_schema.converter import export_kg_ontology_1
from workbench.meta_schema.models import (
    EvidenceAnchor,
    LiteratureAlignmentManifest,
    LiteratureManifestEntry,
    OntologyBundle,
    ParameterDef,
    PropertyDef,
    RelationType,
    SourceRecord,
)
from workbench.qa_engine.llm_config import RuntimeLlmConfig


def _create_member_and_admin_clients(
    data_dir: Path, tmp_path: Path
) -> tuple[TestClient, TestClient, TestClient]:
    corpus_dir = tmp_path / "corpus"
    corpus_dir.mkdir(parents=True, exist_ok=True)
    settings = WorkbenchSettings(
        data_dir=data_dir,
        corpus_dir=corpus_dir,
        auth_enabled=True,
        auth_secret="h0014-blind-review-test-secret",
        invite_code="TEST-INVITE",
        admin_username="admin",
        admin_password="AdminPassword123!",
    )
    app = create_app(settings)

    anon_client = TestClient(app)
    admin_client = TestClient(app)
    r_admin = admin_client.post(
        "/api/v1/auth/login",
        json={"username": "admin", "password": "AdminPassword123!"},
    )
    assert r_admin.status_code == 200, r_admin.text

    member_client = TestClient(app)
    r_mem = member_client.post(
        "/api/v1/auth/register",
        json={
            "username": "member1",
            "display_name": "Member One",
            "password": "MemberPassword123!",
            "invite_code": "TEST-INVITE",
        },
    )
    assert r_mem.status_code in (200, 201), r_mem.text
    return anon_client, member_client, admin_client


def _seed_vault_paper(ws_dir: Path, vault_dir: Path, text: str) -> LiteratureAlignmentManifest:
    for d in (ws_dir, vault_dir):
        (d / "papers").mkdir(parents=True, exist_ok=True)
        (d / "papers" / "S1.md").write_text(text, encoding="utf-8")
    manifest = LiteratureAlignmentManifest(
        domain_id="steel",
        baseline_version="0.4",
        generated_at="2026-01-01T00:00:00Z",
        entries=[
            LiteratureManifestEntry(
                source_id="S1",
                code_number="S1",
                title="Steel Paper",
                kind="handbook",
                sha256="a" * 64,
                corpus_rel_path="papers/S1.md",
                reading_status="parsed_markdown",
                inclusion_status="included",
                parsed_rel_path="papers/S1.md",
            )
        ],
    )
    (vault_dir / "literature-manifest.json").write_text(
        manifest.model_dump_json(indent=2), encoding="utf-8"
    )
    return manifest


def _sample_analysis() -> dict:
    return {
        "scope": "Steel unified World Model incremental fusion",
        "competency_questions": ["How do composition and heat treatment govern creep service life?"],
        "modeling_decisions": ["Reuse baseline T-Box anchors and expand selected partitions cleanly."],
    }


def _import_simple_steel_draft(client: TestClient, draft_id: str) -> dict:
    payload = {
        "draft_id": draft_id,
        "title": "钢铁 M2 工艺与 M5 服役增量草稿",
        "draft_label": "V0.5-draft",
        "import_mode": "subgraph_upsert",
        "payload": {
            "upserts": {
                "entity_types": [
                    {
                        "code": "QuenchTempering",
                        "name": "调质热处理",
                        "parent": "HotRollingProcess",
                        "definition": "对热轧钢材进行淬火加高温回火的调质工艺工序。",
                        "module": "制备与工艺",
                        "evidence": [
                            {
                                "source_id": "S1",
                                "location": "Section 2",
                                "quote": "Steel quenching and tempering improves toughness.",
                                "modeling_reason": "M2 工艺下位子类",
                            }
                        ],
                    },
                    {
                        "code": "CreepFatigueFailure",
                        "name": "蠕变疲劳失效",
                        "parent": "SteelMaterialRoot",
                        "definition": "高温长期服役载荷下钢材发生的蠕变与疲劳交互失效现象。",
                        "module": "服役表现",
                        "evidence": [
                            {
                                "source_id": "S1",
                                "location": "Section 3",
                                "quote": "High temperature service induces creep fatigue failure.",
                                "modeling_reason": "M5 新扩充服役分区",
                            }
                        ],
                    },
                ],
                "relation_types": [],
                "properties": [],
                "parameter_catalog": [],
            },
            "sources": [
                {
                    "id": "S1",
                    "name": "Steel Heat Treatment and Service Life",
                    "kind": "handbook",
                }
            ],
        },
    }
    res = client.post("/api/v1/domains/steel/drafts/import-json", json=payload)
    assert res.status_code == 201, res.text
    return res.json()


def test_p1_1_draft_module_review_requires_admin_and_validates_params(tmp_path: Path) -> None:
    """P1-1: PATCH /domains/{id}/drafts/{draft_id}/module-reviews/{module_id} enforces require_admin (401/403/200) & validates params."""
    data_dir = _seed_world_model_repo(tmp_path)
    anon_client, member_client, admin_client = _create_member_and_admin_clients(data_dir, tmp_path)

    _import_simple_steel_draft(admin_client, "draft-auth-check")
    url = "/api/v1/domains/steel/drafts/draft-auth-check/module-reviews/M2"

    # Unauthenticated -> 401
    r_anon = anon_client.patch(url, json={"status": "approved", "comment": "unauth"})
    assert r_anon.status_code == 401, r_anon.text

    # Member -> 403 Forbidden
    r_member = member_client.patch(url, json={"status": "approved", "comment": "member attempt"})
    assert r_member.status_code == 403, r_member.text

    # Admin with invalid module_id -> 422
    r_bad_mod = admin_client.patch(
        "/api/v1/domains/steel/drafts/draft-auth-check/module-reviews/M9",
        json={"status": "approved"},
    )
    assert r_bad_mod.status_code == 422, r_bad_mod.text

    # Admin with invalid draft_id -> 422
    r_bad_draft = admin_client.patch(
        "/api/v1/domains/steel/drafts/bad$draft/module-reviews/M2",
        json={"status": "approved"},
    )
    assert r_bad_draft.status_code == 422, r_bad_draft.text

    # Admin with valid params -> 200
    r_ok = admin_client.patch(url, json={"status": "approved", "comment": "工艺专家已审定"})
    assert r_ok.status_code == 200, r_ok.text
    m2 = next(m for m in r_ok.json()["module_summary"] if m["module_id"] == "M2")
    assert m2["review_status"] == "approved"
    assert m2["comment"] == "工艺专家已审定"


def test_p1_2_g13_tbox_blocks_all_four_groups_and_allows_cross_module_fusion(
    tmp_path: Path, monkeypatch
) -> None:
    """P1-2: G13 blocks unselected mutations/deletions across all 4 groups and blocks both evaluator & session submit."""
    data_dir = _seed_world_model_repo(tmp_path)
    base_bundle = read_release_bundle(data_dir, "steel", "0.4")

    # Enrich baseline bundle in memory with an unselected M1 relation, property, and parameter
    m1_rel = RelationType(
        code="hasCompositionItem",
        name="包含化学组分",
        source=["SteelMaterialRoot"],
        target=["AlloyComposition"],
        definition="批次包含的化学成分条目关系。",
        module="成分与配方",
        evidence=[EvidenceAnchor(source_id="S1", location="p1", quote="batch has composition", modeling_reason="M1")],
    )
    m1_prop = PropertyDef(
        code="batchGradeCode",
        name="牌号编码",
        owners=["AlloyComposition"],
        datatype="xsd:string",
        definition="材料批次对应的标准牌号编码。",
        module="成分与配方",
        evidence=[EvidenceAnchor(source_id="S1", location="p1", quote="grade code", modeling_reason="M1")],
    )
    m1_param = ParameterDef(
        code="carbonContentPct",
        name="碳含量",
        owners=["AlloyComposition"],
        units=["wt%"],
        definition="钢坯基体的碳元素质量分数。",
        module="成分与配方",
        evidence=[EvidenceAnchor(source_id="S1", location="p1", quote="carbon wt%", modeling_reason="M1")],
    )
    rich_base = base_bundle.model_copy(
        update={
            "relation_types": [*base_bundle.relation_types, m1_rel],
            "properties": [*base_bundle.properties, m1_prop],
            "parameter_catalog": [*base_bundle.parameter_catalog, m1_param],
        }
    )

    # 1. Mutating unselected M1 items across ALL 4 groups MUST yield hard errors
    bad_mutations = {
        "entity_types": [
            {"code": "AlloyComposition", "name": "合金化学成分", "definition": "被错误篡改的 M1 定义"}
        ],
        "relation_types": [
            {
                "code": "hasCompositionItem",
                "name": "包含化学组分",
                "source": ["HotRollingProcess"],
                "target": ["AlloyComposition"],
                "definition": "批次包含的化学成分条目关系。",
            }
        ],
        "properties": [
            {
                "code": "batchGradeCode",
                "name": "牌号编码",
                "owners": ["AlloyComposition"],
                "datatype": "xsd:integer",
                "definition": "被篡改的属性定义",
            }
        ],
        "parameter_catalog": [
            {
                "code": "carbonContentPct",
                "name": "碳含量",
                "owners": ["AlloyComposition"],
                "units": ["ppm"],
                "definition": "钢坯基体的碳元素质量分数。",
            }
        ],
    }
    errs, _warns = check_g13_tbox_fusion_stability(
        baseline_bundle=rich_base,
        additions=bad_mutations,
        target_module_ids=["M5"],
    )
    assert any("AlloyComposition" in e for e in errs), errs
    assert any("hasCompositionItem" in e for e in errs), errs
    assert any("batchGradeCode" in e for e in errs), errs
    assert any("carbonContentPct" in e for e in errs), errs

    # 2. Deleting unselected M1 relation/property/parameter or core T-Box root -> hard errors
    del_errs, _ = check_g13_tbox_fusion_stability(
        baseline_bundle=rich_base,
        additions={},
        deprecate_codes=["SteelMaterialRoot", {"code": "hasCompositionItem"}],
        explicit_deletes=["batchGradeCode", "carbonContentPct"],
        target_module_ids=["M5"],
    )
    assert len(del_errs) == 4, del_errs

    # 3. Legal incremental fusion: subclass under baseline T-Box + new M5 param + new cross-module relation -> 0 errors!
    legal_fusion = {
        "entity_types": [
            {
                "code": "CreepRuptureEvent",
                "name": "蠕变断裂事件",
                "parent": "SteelMaterialRoot",
                "definition": "服役条件下钢材发生蠕变断裂的事件。",
                "module": "服役表现",
            }
        ],
        "relation_types": [
            {
                "code": "undergoesServiceFailure",
                "name": "发生服役失效",
                "source": ["AlloyComposition", "HotRollingProcess"],
                "target": ["CreepRuptureEvent"],
                "definition": "连接既有 M1/M2 基线类与新增 M5 服役失效类的跨模块关联边。",
                "module": "服役表现",
            }
        ],
        "properties": [
            {
                "code": "serviceEnvironmentType",
                "name": "服役环境类型",
                "owners": ["CreepRuptureEvent"],
                "datatype": "xsd:string",
                "definition": "服役介质环境分类。",
                "module": "服役表现",
            }
        ],
        "parameter_catalog": [
            {
                "code": "creepRuptureHours",
                "name": "蠕变断裂寿命",
                "owners": ["CreepRuptureEvent"],
                "units": ["h"],
                "definition": "给定应力与温度下的持久断裂时间。",
                "module": "服役表现",
            }
        ],
    }
    ok_errs, _ = check_g13_tbox_fusion_stability(
        baseline_bundle=rich_base,
        additions=legal_fusion,
        target_module_ids=["M5"],
    )
    assert ok_errs == [], ok_errs

    # 4. End-to-end evaluator (`review_evaluator.py`) hard-blocks G13 T-Box violation
    ws_dir = tmp_path / "eval_ws"
    vault_dir = tmp_path / "eval_vault"
    manifest = _seed_vault_paper(
        ws_dir, vault_dir, "MaterialBatch core definition in paper S1.\n"
    )
    (ws_dir / "draft.json").write_text(
        json.dumps(
            {
                "analysis": _sample_analysis(),
                "additions": {
                    "entity_types": [
                        {
                            "code": "CreepRuptureFailure",
                            "name": "蠕变断裂失效",
                            "parent": "SteelMaterialRoot",
                            "definition": "高温长期服役条件下的蠕变断裂失效。",
                            "module": "服役表现",
                        }
                    ],
                    "relation_types": [],
                    "properties": [],
                    "parameter_catalog": [],
                },
                "deprecate": ["SteelMaterialRoot"],
                "evidence": [
                    {
                        "code": "CreepRuptureFailure",
                        "source_id": "S1",
                        "location": "p1",
                        "quote": "MaterialBatch core definition in paper S1.",
                        "modeling_reason": "M5 service failure",
                    }
                ],
                "sources": [
                    {"id": "S1", "name": "Steel Paper", "kind": "handbook"}
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    eval_res = evaluate_and_review_draft(
        workspace_dir=ws_dir,
        vault_dir=vault_dir,
        domain_manifest=manifest,
        draft_rel_path="draft.json",
        baseline_bundle=base_bundle,
        topic_prompt="M5",
        runtime_llm=RuntimeLlmConfig(online=False, mode="offline", source="stub"),
        run_llm_review=False,
        target_module_ids=["M5"],
    )
    assert eval_res["overall_approved"] is False
    assert eval_res["stage"] == "tbox_stability_gate"
    assert eval_res["deterministic_gate"]["tbox_errors"]

    # 5. End-to-end `submit_session_draft_for_audit` (`session_service.py`) hard-blocks G13 violation
    monkeypatch.setenv("ONTOLOGY_LLM_OFFLINE", "1")
    actor = ActorContext(name="admin", email="admin@test.local", role="admin")
    sid = "bld_g13block01"
    create_extraction_session_record(
        data_dir,
        session_id=sid,
        mode="incremental",
        domain_id="steel",
        domain_name="钢铁",
        baseline_version="0.4",
        target_module_id="M1",
        target_module_ids=["M1", "M5"],
        title="G13 阻断测试",
    )
    dirs = get_extraction_session_dirs(data_dir, sid)
    studio_dir = dirs["host_vault_dir"] / "approved_studio_bundle"
    studio_dir.mkdir(parents=True, exist_ok=True)
    # Build a valid kg-ontology-1 studio ontology.json that mutates baseline core T-Box SteelMaterialRoot's parent!
    bad_studio = export_kg_ontology_1(base_bundle)
    for ent in bad_studio["entity_types"]:
        if ent["code"] == "SteelMaterialRoot":
            ent["parent"] = "HotRollingProcess"
            ent["definition"] = "被篡改的顶层 T-Box 父类"
    (studio_dir / "ontology.json").write_text(json.dumps(bad_studio, ensure_ascii=False), encoding="utf-8")
    update_extraction_session_record(
        data_dir,
        sid,
        {"private_draft": {"draft": {"title": "G13 test"}, "auto_review": None}},
    )
    with pytest.raises(GateBlockedError, match="G13_TBOX_STABILITY"):
        submit_session_draft(
            data_dir=data_dir,
            corpus_dir=tmp_path,
            actor=actor,
            session_id=sid,
            stub_mode=True,
        )


def test_p1_3_p1_4_p2_2_version_isolated_differentiated_maturity_and_sidecar(tmp_path: Path) -> None:
    """P1-3, P1-4, P2-2: Release preserves M2=approved & M5=pending, writes sidecar, and isolates v0.4 from v0.5."""
    data_dir = _seed_world_model_repo(tmp_path)

    # First verify idempotent migration from legacy `(domain_id, module_id)` schema!
    sqlite_path = init_sqlite_db(data_dir)
    with get_db_connection(sqlite_path) as conn:
        conn.execute("DROP TABLE IF EXISTS domain_module_reviews")
        conn.execute(
            """
            CREATE TABLE domain_module_reviews (
                domain_id TEXT NOT NULL,
                module_id TEXT NOT NULL,
                version TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'approved',
                maturity_label TEXT NOT NULL DEFAULT '',
                reviewer TEXT NOT NULL DEFAULT '',
                comment TEXT NOT NULL DEFAULT '',
                updated_at TEXT NOT NULL,
                PRIMARY KEY (domain_id, module_id)
            )
            """
        )
        conn.execute(
            "INSERT INTO domain_module_reviews VALUES ('steel', 'M1', '0.4', 'approved', '已审定 v0.4', '张工', '老版本 M1', '2026-01-01T00:00:00Z')"
        )
    ensure_module_review_table(data_dir)
    with get_db_connection(sqlite_path) as conn:
        cols = [r["name"] for r in conn.execute("PRAGMA table_info(domain_module_reviews)").fetchall()]
        assert "target_ref" in cols
        row = conn.execute(
            "SELECT * FROM domain_module_reviews WHERE domain_id='steel' AND target_ref='release:0.4' AND module_id='M1'"
        ).fetchone()
        assert row is not None and row["reviewer"] == "张工"

    client = TestClient(create_app(WorkbenchSettings(data_dir=data_dir)))
    _import_simple_steel_draft(client, "draft-diff-maturity")

    # Expert signs off ONLY M2 = approved, leaves M5 = pending!
    r_m2 = client.patch(
        "/api/v1/domains/steel/drafts/draft-diff-maturity/module-reviews/M2",
        json={"status": "approved", "comment": "产线工艺专家已审定调质热处理"},
    )
    assert r_m2.status_code == 200, r_m2.text

    # Release v0.5
    r_rel = client.post(
        "/api/v1/domains/steel/drafts/draft-diff-maturity/approve-release",
        json={"new_version": "0.5", "review_comment": "先发布 M2 已审定与 M5 待审定融合版"},
    )
    assert r_rel.status_code == 200, r_rel.text

    # 1. Sidecar `releases/0.5/module_maturity.json` exists & preserves M2=approved, M5=pending, M1 inherited from v0.4!
    sidecar_05 = release_module_maturity_path(data_dir, "steel", "0.5")
    assert sidecar_05.is_file(), f"Missing sidecar {sidecar_05}"
    # Legacy v0.4 directory MUST NOT have a newly written sidecar
    assert not release_module_maturity_path(data_dir, "steel", "0.4").exists()

    # 2. Query v0.5 maturity -> M2=approved (v0.5), M5=pending (v0.5), M1=approved (inherited v0.4 by 张工)
    r_mat_05 = client.get("/api/v1/domains/steel/module-maturity?version=0.5")
    assert r_mat_05.status_code == 200
    mods_05 = {m["module_id"]: m for m in r_mat_05.json()["modules"]}
    assert mods_05["M2"]["review_status"] == "approved"
    assert mods_05["M2"]["version"] == "0.5"
    assert mods_05["M5"]["review_status"] == "pending"
    assert mods_05["M5"]["version"] == "0.5"
    assert mods_05["M1"]["review_status"] == "approved"
    assert mods_05["M1"]["version"] == "0.4"
    assert mods_05["M1"]["reviewer"] == "张工"

    # 3. Query historical v0.4 maturity -> ZERO contamination from v0.5!
    r_mat_04 = client.get("/api/v1/domains/steel/module-maturity?version=0.4")
    assert r_mat_04.status_code == 200
    mods_04 = {m["module_id"]: m for m in r_mat_04.json()["modules"]}
    assert mods_04["M5"]["review_status"] == "unbuilt"
    assert mods_04["M2"]["version"] == "0.4"
    assert mods_04["M2"]["comment"] == ""

    # 4. Simulate clean repo clone (empty SQLite table): v0.5 still reads exact differentiated maturity from sidecar!
    with get_db_connection(sqlite_path) as conn:
        conn.execute("DELETE FROM domain_module_reviews")
    r_mat_05_clone = client.get("/api/v1/domains/steel/module-maturity?version=0.5")
    assert r_mat_05_clone.status_code == 200
    mods_05_clone = {m["module_id"]: m for m in r_mat_05_clone.json()["modules"]}
    assert mods_05_clone["M2"]["review_status"] == "approved"
    assert mods_05_clone["M5"]["review_status"] == "pending"


def test_p2_1_sandbox_cli_target_modules_multi_module_validation(tmp_path: Path, monkeypatch) -> None:
    """P2-1: `sandbox_cli.py validate --target-modules M1,M2,M5` passes full list through bridge without false G12 block."""
    data_dir = _seed_world_model_repo(tmp_path)
    base_bundle = read_release_bundle(data_dir, "steel", "0.4")

    ws_dir = tmp_path / "sbx_ws"
    vault_dir = tmp_path / "sbx_vault"
    audit_dir = tmp_path / "sbx_audit"
    audit_dir.mkdir(parents=True)
    manifest = _seed_vault_paper(
        ws_dir,
        vault_dir,
        "Alloy composition grade C45, quenching heat treatment step, and creep service failure life.\n",
    )
    (ws_dir / "draft.json").write_text(
        json.dumps(
            {
                "analysis": _sample_analysis(),
                "additions": {
                    "entity_types": [
                        {
                            "code": "C45AlloyGrade",
                            "name": "C45合金牌号",
                            "parent": "SteelMaterialRoot",
                            "definition": "中碳优质结构钢化学成分牌号。",
                            "module": "成分与配方",
                        },
                        {
                            "code": "QuenchingStep",
                            "name": "淬火工艺步骤",
                            "parent": "HotRollingProcess",
                            "definition": "热轧后快速冷却淬火工艺步骤。",
                            "module": "制备与工艺",
                        },
                        {
                            "code": "CreepServiceFailure",
                            "name": "蠕变服役失效",
                            "parent": "SteelMaterialRoot",
                            "definition": "长期高温服役条件下的蠕变失效模式。",
                            "module": "服役表现",
                        },
                    ],
                    "relation_types": [],
                    "properties": [],
                    "parameter_catalog": [],
                },
                "evidence": [
                    {
                        "code": "C45AlloyGrade",
                        "source_id": "S1",
                        "location": "p1",
                        "quote": "Alloy composition grade C45",
                        "modeling_reason": "M1 牌号",
                    },
                    {
                        "code": "QuenchingStep",
                        "source_id": "S1",
                        "location": "p1",
                        "quote": "quenching heat treatment step",
                        "modeling_reason": "M2 工艺",
                    },
                    {
                        "code": "CreepServiceFailure",
                        "source_id": "S1",
                        "location": "p1",
                        "quote": "creep service failure life",
                        "modeling_reason": "M5 服役",
                    },
                ],
                "sources": [
                    {
                        "id": "S1",
                        "name": "Steel Multi-Module Paper",
                        "kind": "handbook",
                    }
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    bridge = ExtractionLoopbackBridge(
        workspace_dir=ws_dir,
        vault_dir=vault_dir,
        audit_dir=audit_dir,
        domain_manifest=manifest,
        baseline_bundle=base_bundle,
        topic_prompt="M1+M2+M5",
        runtime_llm=RuntimeLlmConfig(online=False, mode="offline", source="stub"),
        stub_mode=True,
        use_unix_socket=False,
    )
    port = bridge.start()
    try:
        monkeypatch.setenv("EXTRACTION_BRIDGE_URL", f"http://127.0.0.1:{port}")
        monkeypatch.setenv("EXTRACTION_BRIDGE_TOKEN", bridge.token)
        monkeypatch.chdir(ws_dir)

        parser = sandbox_cli.build_parser()
        args_multi = parser.parse_args(
            ["validate", "--draft", "draft.json", "--target-modules", "M1,M2,M5"]
        )
        rc_multi = sandbox_cli.cmd_validate(args_multi)
        assert rc_multi == 0, f"Expected exit 0 for M1,M2,M5 multi-module draft, last={bridge.validate_calls[-1]}"

        # Contrast: validating the SAME draft with only `--target-module M1` MUST fail G12 on M2/M5
        args_single = parser.parse_args(
            ["validate", "--draft", "draft.json", "--target-module", "M1"]
        )
        rc_single = sandbox_cli.cmd_validate(args_single)
        assert rc_single == 2
        assert bridge.validate_calls[-1]["stage"] == "module_boundary_gate"
    finally:
        bridge.stop()
