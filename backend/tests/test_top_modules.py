"""M1–M8 顶层全景本体权威源、平台矩阵与单模块问答边界守卫的确定性测试。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from workbench.config import WorkbenchSettings
from workbench.main import create_app
from workbench.meta_schema.models import EntityType, OntologyBundle
from workbench.modules import (
    LEGACY_MODULE_MAP,
    MODULE_IDS,
    bundle_module_index,
    classify_question_module,
    guard_cross_module,
    map_term_to_module,
    material_module_cells,
    module_definitions,
    module_label,
    module_tag,
    normalize_module_id,
    platform_module_matrix,
    score_modules,
)
from workbench.qa_engine.sessions import create_session, list_sessions

from test_governance_and_qa import _setup_temp_data_repo


def _bundle() -> OntologyBundle:
    return OntologyBundle(
        domain_id="probe",
        domain_name="探针域",
        version="1.0.0",
        sha256="probe",
        entity_types=[
            EntityType(code="A1", name="磷酸铁锂", module="材料", iri="urn:probe:A1"),
            EntityType(code="A2", name="球磨工序", module="工序", iri="urn:probe:A2"),
            EntityType(code="A3", name="晶粒度统计", module="未知模块", iri="urn:probe:A3"),
            EntityType(code="A4", name="退役电池循环衰减", module="", iri="urn:probe:A4"),
        ],
        relation_types=[],
        properties=[],
        parameter_catalog=[],
        sources=[],
    )


def test_module_definitions_two_domain_eight_modules() -> None:
    defs = module_definitions()
    assert [d["id"] for d in defs] == list(MODULE_IDS)
    assert [d["label"] for d in defs] == [
        "成分与配方",
        "制备与工艺",
        "多尺度结构",
        "本征性能",
        "服役表现",
        "工具与手段",
        "认知活动",
        "观测数据",
    ]
    assert [d["domain"] for d in defs[:5]] == ["ontic"] * 5
    assert [d["domain"] for d in defs[5:]] == ["epistemic"] * 3
    # 外部标准复用锚点与留白边界必须显式存在
    assert "chebi:ChemicalEntity" in defs[0]["reuse"]
    assert "iof:ManufacturingProcess" in defs[1]["reuse"]
    assert "cif:CrystalStructure" in defs[2]["reuse"]
    assert "qudt:QuantityKind" in defs[3]["reuse"]
    assert defs[4]["reuse"] == []
    assert "CHAMEO:CharacterizationMethod" in defs[5]["reuse"]
    assert "prov:Activity" in defs[6]["reuse"]
    assert "dcat:Dataset" in defs[7]["reuse"]


def test_normalize_module_id_and_tags() -> None:
    assert normalize_module_id("M2") == "M2"
    assert normalize_module_id("m5") == "M5"
    assert normalize_module_id("7") == "M7"
    assert normalize_module_id(" L0.5 ") is None
    assert normalize_module_id(None) is None
    assert module_label("M4") == "本征性能"
    assert module_tag("M4") == "[M4 本征性能]"
    assert module_tag("L05") == ""


def test_legacy_term_mapping_is_deterministic() -> None:
    assert map_term_to_module("工序") == "M2"
    assert map_term_to_module("材料") == "M1"
    assert map_term_to_module("检测") == "M7"
    assert map_term_to_module("指标") == "M4"
    assert map_term_to_module("炉批追溯") == "M1"
    assert map_term_to_module("量值与测量") == "M8"
    assert map_term_to_module("指标边界") == "M8"
    # 未知模块字段 → 名称关键词兜底（长词优先）
    assert map_term_to_module("未知模块", "晶粒度") == "M3"
    assert map_term_to_module("", "退役电池循环衰减") == "M5"
    assert map_term_to_module("", "球磨工序参数") == "M2"
    assert map_term_to_module("乱码", "完全无关词") is None
    # 旧模块表里没有旧 MatAI-Core 层级键
    assert "L05" not in LEGACY_MODULE_MAP
    assert "P本征理化性质" not in LEGACY_MODULE_MAP


def test_bundle_module_index_buckets_terms() -> None:
    index = bundle_module_index(_bundle())
    assert index["M1"]["term_count"] == 1
    assert index["M2"]["term_count"] == 1
    assert index["M3"]["term_count"] == 1  # 名称关键词兜底（晶粒度）
    assert index["M5"]["term_count"] == 1  # 名称关键词兜底（循环衰减）
    assert index["M4"]["term_count"] == 0
    assert index["M8"]["term_count"] == 0


def test_question_module_classification_is_literal() -> None:
    assert classify_question_module("烧结温区曲线与气氛怎么设定") == "M2"
    assert classify_question_module("循环寿命衰减与失效机理") == "M5"
    assert classify_question_module("晶粒度与孔隙率如何统计") == "M3"
    assert classify_question_module("这套数据集的量值与单位怎么记") == "M8"
    assert classify_question_module("今天天气怎么样") is None
    scores = score_modules("烧结工艺与晶粒结构")
    assert scores["M2"] >= 1 and scores["M3"] >= 1


def test_guard_cross_module_blocks_and_routes() -> None:
    # 锁在 M2，问 M5 → 越界
    out = guard_cross_module("循环寿命衰减随工况如何演化", "M2", built_modules=["M4"])
    assert out["in_scope"] is False
    assert out["target_module"] == "M5"
    assert out["target_label"] == "服役表现"
    assert out["built"] is False
    # 锁在 M2，问 M2 → 域内
    ok = guard_cross_module("烧结温区曲线怎么设定", "M2", built_modules=[])
    assert ok["in_scope"] is True
    # 未锁模块 → 不拦截
    unlocked = guard_cross_module("循环寿命衰减", None)
    assert unlocked["in_scope"] is True and unlocked["target_module"] == "M5"


def test_platform_matrix_and_material_cells_over_temp_repo(tmp_path: Path) -> None:
    data_dir, _actor = _setup_temp_data_repo(tmp_path)
    matrix = platform_module_matrix(data_dir)
    lfp = next(m for m in matrix["materials"] if m["material_id"] == "lfp")
    assert set(lfp["modules"]) == set(MODULE_IDS)
    assert lfp["modules"]["M1"]["built"] is True
    assert lfp["modules"]["M2"]["built"] is True
    assert lfp["modules"]["M7"]["built"] is True
    # 合成 LFP 没有结构/服役/工具/数据术语，应标未建
    assert lfp["modules"]["M3"]["built"] is False
    assert lfp["modules"]["M5"]["built"] is False
    assert lfp["head_version"]

    cells = material_module_cells(data_dir, "lfp")
    assert cells["version"] == lfp["head_version"]
    assert len(cells["modules"]) == 8


def test_module_api_endpoints(tmp_path: Path, monkeypatch: Any) -> None:
    data_dir, _actor = _setup_temp_data_repo(tmp_path)
    monkeypatch.setenv("ONTOLOGY_DATA_DIR", str(data_dir))
    client = TestClient(create_app(WorkbenchSettings(data_dir=data_dir)))

    mods = client.get("/api/v1/top-modules").json()["modules"]
    assert [m["id"] for m in mods] == list(MODULE_IDS)

    matrix = client.get("/api/v1/module-matrix").json()
    assert any(m["material_id"] == "lfp" for m in matrix["materials"])

    idx = client.get("/api/v1/domains/lfp/module-index").json()
    assert len(idx["modules"]) == 8

    # 建一个锁在 M2 的会话，再对越界问题取分流结果
    created = client.post(
        "/api/v1/agent/sessions",
        json={"domain_id": "lfp", "module_id": "M2", "title": "[M2 制备与工艺] 探针"},
    ).json()["session"]
    assert created["module_id"] == "M2"

    guard = client.post(
        "/api/v1/qa/module-guard",
        json={
            "question": "这批材料循环寿命衰减随工况如何演化",
            "locked_module": "M2",
            "domain_id": "lfp",
        },
    ).json()
    assert guard["in_scope"] is False
    assert guard["target_module"] == "M5"
    assert guard["built"] is False
    assert guard["existing_session_id"] is None

    in_scope = client.post(
        "/api/v1/qa/module-guard",
        json={"question": "球磨工序参数如何设定", "locked_module": "M2", "domain_id": "lfp"},
    ).json()
    assert in_scope["in_scope"] is True


def test_session_module_lock_survives_first_message(tmp_path: Path) -> None:
    data_dir, _actor = _setup_temp_data_repo(tmp_path)
    sess = create_session(data_dir, domain_id="lfp", version="1.0.0+import.13", module_id="M3")
    assert sess["module_id"] == "M3"
    rows = list_sessions(data_dir, "lfp")
    assert any(r["module_id"] == "M3" for r in rows)
    filtered = list_sessions(data_dir, "lfp", module_id="M3")
    assert len(filtered) == 1
