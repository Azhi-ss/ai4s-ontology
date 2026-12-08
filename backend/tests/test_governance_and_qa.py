"""Tests for Governance, Plugin Host, API routes, Git tagging, AST decoupling, and QA Engine."""

from __future__ import annotations

import ast
import json
import subprocess
from pathlib import Path

from fastapi.testclient import TestClient

from workbench.actor import ActorContext
from workbench.config import WorkbenchSettings
from workbench.governance.git_repo import ensure_data_git_repo, list_domain_git_history
from workbench.governance.maturity_gaps import extract_factual_gaps, resolve_term_stages
from workbench.governance.store import (
    domain_dir,
    get_sqlite_path,
    init_sqlite_db,
    rebuild_fts_index,
    sync_registry_for_domain,
    write_maturity,
    write_release_snapshot,
    write_stage_mapping,
)
from workbench.main import create_app
from workbench.meta_schema.converter import compute_canonical_sha256, export_kg_ontology_1
from workbench.meta_schema.models import (
    EntityType,
    EvidenceAnchor,
    MaturityCell,
    OntologyBundle,
    ParameterDef,
    PropertyDef,
    RelationType,
    SourceRecord,
    StageMappingSpec,
    StageRule,
)
from workbench.plugin_host.prompt_assembler import assemble_extraction_prompt
from workbench.qa_engine.graph_explorer import find_relation_paths, search_tbox
from workbench.qa_engine.tbox_qa import answer_tbox_question


def _make_synthetic_lfp_bundle(version: str = "1.0.0+import.13") -> OntologyBundle:
    sources = [
        SourceRecord(
            id="S0",
            name="项目语义建模方法",
            kind="project_design",
            reading_status="共性骨架",
        ),
        SourceRecord(
            id="LFPP_1",
            name="Sand milling and spray drying of LFP",
            kind="research_article",
            doi="10.3390/esa3030014",
            local_file="missing_fulltext/esa3030014.pdf",
            reading_status="已核对",
        ),
    ]
    entities = [
        EntityType(
            code="E167b10abc6",
            name="制造对象",
            definition="制造对象顶层类",
            parent=None,
            iri="urn:test:E167b10abc6",
            module="对象",
            audit_status="项目公共语义骨架",
        ),
        EntityType(
            code="Eb2548636f0",
            name="活动",
            definition="活动顶层类",
            parent=None,
            iri="urn:test:Eb2548636f0",
            module="活动",
            audit_status="项目公共语义骨架",
        ),
        EntityType(
            code="E72f1cf759c",
            name="条件",
            definition="条件与结果顶层类",
            parent=None,
            iri="urn:test:E72f1cf759c",
            module="条件",
            audit_status="项目公共语义骨架",
        ),
        EntityType(
            code="Ece60171d74",
            name="材料",
            definition="物料与原料",
            parent="E167b10abc6",
            iri="urn:test:Ece60171d74",
            module="材料",
            audit_status="项目公共语义骨架",
        ),
        EntityType(
            code="E6b2cf249ed",
            name="批次",
            definition="生产批次",
            parent="E167b10abc6",
            iri="urn:test:E6b2cf249ed",
            module="对象",
            audit_status="项目公共语义骨架",
        ),
        EntityType(
            code="E2e42e7b835",
            name="工艺步骤",
            definition="标准工艺步骤",
            parent="Eb2548636f0",
            iri="urn:test:E2e42e7b835",
            module="工序",
            audit_status="项目公共语义骨架",
        ),
        EntityType(
            code="E3792dae1dc",
            name="工艺执行",
            definition="工艺执行记录",
            parent="Eb2548636f0",
            iri="urn:test:E3792dae1dc",
            module="工序",
            audit_status="项目公共语义骨架",
        ),
        EntityType(
            code="E28ec1092f3",
            name="喷雾干燥",
            definition="将前驱体浆料雾化并热风干燥成粉体颗粒",
            parent="E2e42e7b835",
            iri="urn:test:E28ec1092f3",
            module="工序",
            audit_status="正式采用；原始研究方法与结果直接支持",
            evidence=[
                EvidenceAnchor(
                    source_id="LFPP_1",
                    location="§2.1",
                    quote="Sand milling precedes spray drying.",
                    doi="10.3390/esa3030014",
                )
            ],
        ),
        EntityType(
            code="E3fb848bd92",
            name="砂磨",
            definition="利用研磨介质对浆料进行湿法细磨分散",
            parent="E2e42e7b835",
            iri="urn:test:E3fb848bd92",
            module="工序",
            audit_status="正式采用；原始研究方法与结果直接支持",
            evidence=[
                EvidenceAnchor(
                    source_id="LFPP_1",
                    location="§2.1",
                    quote="Sand milling precedes spray drying.",
                )
            ],
        ),
        EntityType(
            code="E43b6c32fad",
            name="检测活动",
            definition="表征与检测操作活动",
            parent="Eb2548636f0",
            iri="urn:test:E43b6c32fad",
            module="检测",
            audit_status="项目公共语义骨架",
        ),
        EntityType(
            code="E1554a82299",
            name="检测结果",
            definition="检测活动生成的数值或判定结果",
            parent="E72f1cf759c",
            iri="urn:test:E1554a82299",
            module="检测",
            audit_status="项目公共语义骨架",
        ),
        EntityType(
            code="Ecandidate01",
            name="待验证前驱体团聚体",
            definition="待审候选词项",
            parent="Ece60171d74",
            iri="urn:test:Ecandidate01",
            module="材料",
            audit_status="候选；缺独立的实际设备或工序证据",
        ),
    ]
    relations = [
        RelationType(
            code="implementsStep",
            name="实现工艺步骤",
            definition="工艺执行实现对应工艺步骤",
            source=["E3792dae1dc"],
            target=["E2e42e7b835"],
            iri="urn:test:implementsStep",
            module="关系",
            audit_status="项目公共语义骨架",
        ),
        RelationType(
            code="hasOutput",
            name="产出",
            definition="工艺执行产出批次或材料",
            source=["E3792dae1dc"],
            target=["E6b2cf249ed", "Ece60171d74"],
            iri="urn:test:hasOutput",
            module="关系",
            audit_status="项目公共语义骨架",
        ),
        RelationType(
            code="testedBy",
            name="由…检测",
            definition="批次由检测活动检测",
            source=["E6b2cf249ed"],
            target=["E43b6c32fad"],
            iri="urn:test:testedBy",
            module="关系",
            audit_status="项目公共语义骨架",
        ),
        RelationType(
            code="producesResult",
            name="产生结果",
            definition="检测活动产生检测结果",
            source=["E43b6c32fad"],
            target=["E1554a82299"],
            iri="urn:test:producesResult",
            module="关系",
            audit_status="项目公共语义骨架",
        ),
    ]
    properties = [
        PropertyDef(
            code="batchCode",
            name="批次号",
            definition="生产批次唯一编号",
            owners=["E6b2cf249ed"],
            datatype="xsd:string",
            iri="urn:test:batchCode",
            module="属性",
            audit_status="项目公共语义骨架",
        )
    ]
    parameters = [
        ParameterDef(
            code="moisture",
            name="水分",
            definition="粉体或干燥后物料的残余水分含量",
            units=["%", "mg/kg"],
            owners=[],
            iri="urn:test:moisture",
            module="指标",
            audit_status="正式采用；标准原页连续原文支持",
            evidence=[
                EvidenceAnchor(
                    source_id="LFPP_1",
                    location="§2.3",
                    quote="Moisture content after spray drying is controlled.",
                )
            ],
        )
    ]
    bundle = OntologyBundle(
        domain_id="lfp",
        domain_name="磷酸铁锂（LFP）",
        version=version,
        sha256="",
        root_code="E167b10abc6",
        entity_types=entities,
        relation_types=relations,
        properties=properties,
        parameter_catalog=parameters,
        sources=sources,
        domain_rules="数值角色区分设定值与实测值。",
    )
    sha = compute_canonical_sha256(bundle.model_dump(mode="json"))
    return bundle.model_copy(update={"sha256": sha})


def _make_stage_spec(domain_id: str = "lfp") -> StageMappingSpec:
    return StageMappingSpec(
        domain_id=domain_id,
        shared_foundation_modules=["对象", "活动", "条件", "关系", "属性"],
        shared_foundation_codes=["E167b10abc6", "Eb2548636f0", "E72f1cf759c"],
        rules=[
            StageRule(
                stage="recipe",
                modules=["材料"],
                ancestor_codes=["Ece60171d74"],
                name_keywords=["原料", "材料"],
            ),
            StageRule(
                stage="process",
                modules=["工序"],
                ancestor_codes=["E2e42e7b835", "E3792dae1dc"],
                name_keywords=["砂磨", "喷雾干燥", "工艺"],
            ),
            StageRule(
                stage="characterize",
                modules=["检测", "指标"],
                ancestor_codes=["E43b6c32fad", "E1554a82299"],
                name_keywords=["检测", "水分"],
            ),
            StageRule(
                stage="quality",
                name_keywords=["质量要求", "合格判定"],
            ),
        ],
    )


def _setup_temp_data_repo(tmp_path: Path) -> tuple[Path, ActorContext]:
    data_dir = tmp_path / "data"
    actor = ActorContext(name="test-owner", email="owner@example.com")
    ensure_data_git_repo(data_dir, actor)
    init_sqlite_db(data_dir)

    bundle = _make_synthetic_lfp_bundle()
    kg = export_kg_ontology_1(bundle)
    write_release_snapshot(
        data_dir=data_dir,
        domain_id="lfp",
        version=bundle.version,
        bundle=bundle,
        ontology_json_dict=kg,
        domain_rules=bundle.domain_rules,
        atlas_html="<html><body>atlas</body></html>",
        manifest={"domain_id": "lfp", "version": bundle.version},
    )
    sync_registry_for_domain(
        data_dir=data_dir,
        domain_id="lfp",
        display_name="磷酸铁锂（LFP）",
        owner=actor.name,
        head_version=bundle.version,
    )
    write_stage_mapping(data_dir, "lfp", _make_stage_spec("lfp"))
    write_maturity(
        data_dir,
        "lfp",
        {
            "recipe": MaturityCell(domain_id="lfp", stage="recipe", level=2, source_kind="seed_demo"),
            "process": MaturityCell(domain_id="lfp", stage="process", level=2, source_kind="seed_demo"),
            "characterize": MaturityCell(domain_id="lfp", stage="characterize", level=2, source_kind="seed_demo"),
            "quality": MaturityCell(domain_id="lfp", stage="quality", level=1, source_kind="seed_demo"),
        },
    )

    # Add historical audit JSON with remaining entries (non-v* file) + a v1* file that should be ignored
    audits_dir = domain_dir(data_dir, "lfp") / "history-audits"
    audits_dir.mkdir(parents=True, exist_ok=True)
    (audits_dir / "第1轮_审计.json").write_text(
        json.dumps({"remaining": ["企业内部SOP尚待补录"]}, ensure_ascii=False),
        encoding="utf-8",
    )
    (audits_dir / "v1_初版.json").write_text(
        json.dumps({"remaining": ["v1不应被当作当前缺口"]}, ensure_ascii=False),
        encoding="utf-8",
    )

    rebuild_fts_index(data_dir, "lfp", bundle)
    return data_dir, actor


def test_dynamic_fourth_domain_discovery_in_maturity_matrix(tmp_path: Path, monkeypatch) -> None:
    data_dir, actor = _setup_temp_data_repo(tmp_path)
    monkeypatch.setenv("ONTOLOGY_DATA_DIR", str(data_dir))

    # Drop a 4th domain folder WITHOUT touching registry.json or code
    textile_bundle = OntologyBundle(
        domain_id="textile",
        domain_name="先进纺织",
        version="0.1.0",
        sha256="abc123",
        entity_types=[
            EntityType(
                code="T01",
                name="纱线原料",
                definition="纺纱所用纤维原料",
                iri="urn:textile:T01",
                module="材料",
                audit_status="正式采用",
                source_note="GB/T test",
            )
        ],
    )
    write_release_snapshot(
        data_dir=data_dir,
        domain_id="textile",
        version="0.1.0",
        bundle=textile_bundle,
        ontology_json_dict=export_kg_ontology_1(textile_bundle),
        domain_rules="纺织规则",
        atlas_html="<html></html>",
        manifest={"domain_id": "textile", "version": "0.1.0"},
    )
    (domain_dir(data_dir, "textile") / "domain.json").write_text(
        json.dumps(
            {
                "id": "textile",
                "display_name": "先进纺织",
                "owner": actor.name,
                "head_version": "0.1.0",
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    app = create_app(WorkbenchSettings(data_dir=data_dir))
    client = TestClient(app)

    domains_resp = client.get("/api/v1/domains")
    assert domains_resp.status_code == 200
    domain_ids = [d["id"] for d in domains_resp.json()["domains"]]
    assert "lfp" in domain_ids
    assert "textile" in domain_ids

    matrix_resp = client.get("/api/v1/maturity-matrix")
    assert matrix_resp.status_code == 200
    matrix = matrix_resp.json()
    row_ids = [r["id"] for r in matrix["rows"]]
    assert "textile" in row_ids
    assert "textile" in matrix["cells"]
    assert set(matrix["cells"]["textile"].keys()) == {"recipe", "process", "characterize", "quality"}


def test_gaps_proposals_and_draft_lifecycle_with_git_tag(tmp_path: Path, monkeypatch) -> None:
    data_dir, _actor = _setup_temp_data_repo(tmp_path)
    monkeypatch.setenv("ONTOLOGY_DATA_DIR", str(data_dir))
    app = create_app(WorkbenchSettings(data_dir=data_dir))
    client = TestClient(app)
    headers = {"X-Actor-Name": "alice-owner", "X-Actor-Email": "alice@example.com"}

    # 1. Gaps extraction covers 3 factual sources
    gaps_resp = client.get("/api/v1/domains/lfp/gaps")
    assert gaps_resp.status_code == 200
    gaps_data = gaps_resp.json()
    gap_types = {g["gap_type"] for g in gaps_data["gaps"]}
    assert "candidate_or_missing_quote" in gap_types
    assert "missing_source_file" in gap_types
    assert "historical_unconfirmed" in gap_types
    # v1_初版.json must be excluded
    assert all("v1不应被当作当前缺口" not in g["summary"] for g in gaps_data["gaps"])

    # 2. Proposal creation linked to gap
    target_gap = next(g for g in gaps_data["gaps"] if g["gap_type"] == "candidate_or_missing_quote")
    prop_resp = client.post(
        "/api/v1/domains/lfp/proposals",
        headers=headers,
        json={
            "target_code": target_gap["target_code"],
            "gap_id": target_gap["gap_id"],
            "stage": "recipe",
            "title": "补充待验证前驱体团聚体文献引句",
            "rationale": "从论文§2.2补全原文证据",
        },
    )
    assert prop_resp.status_code == 201
    prop_id = prop_resp.json()["proposal"]["proposal_id"]

    gaps_after = client.get("/api/v1/domains/lfp/gaps").json()["gaps"]
    linked_gap = next(g for g in gaps_after if g["gap_id"] == target_gap["gap_id"])
    assert linked_gap["confirmation_state"] == "linked_proposal"
    assert linked_gap["linked_proposal_id"] == prop_id

    # 3. Draft reject
    rej_import = client.post(
        "/api/v1/domains/lfp/drafts/import",
        headers=headers,
        json={
            "draft_id": "draft-to-reject",
            "title": "将被驳回的草稿",
            "baseline_version": "1.0.0+import.13",
            "import_mode": "subgraph_upsert",
            "upserts": {
                "entity_types": [
                    {
                        "code": "Etemp999",
                        "name": "临时颗粒",
                        "parent": "Ece60171d74",
                        "iri": "urn:test:Etemp999",
                        "audit_status": "候选；待验证",
                    }
                ]
            },
        },
    )
    assert rej_import.status_code == 201
    rej_resp = client.post(
        "/api/v1/domains/lfp/drafts/draft-to-reject/reject",
        headers=headers,
        json={"comment": "命名不规范，驳回重提"},
    )
    assert rej_resp.status_code == 200
    assert rej_resp.json()["draft"]["status"] == "rejected"
    assert rej_resp.json()["draft"]["reviewed_by"] == "alice-owner"

    # 4. Bad draft blocked by StructuralGate (422)
    bad_import = client.post(
        "/api/v1/domains/lfp/drafts/import",
        headers=headers,
        json={
            "draft_id": "draft-bad-cycle",
            "title": "坏补丁（断链）",
            "baseline_version": "1.0.0+import.13",
            "import_mode": "subgraph_upsert",
            "upserts": {
                "entity_types": [
                    {
                        "code": "Ebad001",
                        "name": "断链实体",
                        "parent": "NON_EXISTENT_PARENT",
                        "iri": "urn:test:Ebad001",
                        "audit_status": "正式采用",
                    }
                ]
            },
        },
    )
    assert bad_import.status_code == 201
    assert bad_import.json()["gate_report"]["passed"] is False
    bad_release = client.post(
        "/api/v1/domains/lfp/drafts/draft-bad-cycle/approve-release",
        headers=headers,
        json={"review_comment": "尝试放行"},
    )
    assert bad_release.status_code == 422

    # 5. Valid draft approved & released -> creates release dir, Git commit & Git tag
    good_import = client.post(
        "/api/v1/domains/lfp/drafts/import",
        headers=headers,
        json={
            "draft_id": "draft-good-01",
            "title": "新增微纳分级颗粒概念",
            "baseline_version": "1.0.0+import.13",
            "import_mode": "subgraph_upsert",
            "upserts": {
                "entity_types": [
                    {
                        "code": "Egood001",
                        "name": "分级颗粒",
                        "definition": "按粒径分级得到的粉体颗粒集合",
                        "parent": "Ece60171d74",
                        "iri": "urn:test:Egood001",
                        "module": "材料",
                        "audit_status": "正式采用；原始研究方法与结果直接支持",
                        "evidence": [
                            {
                                "source_id": "LFPP_1",
                                "location": "§2.1",
                                "quote": "Sand milling precedes spray drying.",
                            }
                        ],
                    }
                ]
            },
        },
    )
    assert good_import.status_code == 201
    assert good_import.json()["gate_report"]["passed"] is True

    rel_resp = client.post(
        "/api/v1/domains/lfp/drafts/draft-good-01/approve-release",
        headers=headers,
        json={"review_comment": "准予发版"},
    )
    assert rel_resp.status_code == 200
    rel_data = rel_resp.json()
    assert rel_data["version"] == "1.0.0+import.14"
    assert rel_data["tag"] == "lfp/1.0.0+import.14"

    rel_path = domain_dir(data_dir, "lfp") / "releases" / "1.0.0+import.14"
    for fname in ("bundle.json", "ontology.json", "domain-rules.txt", "atlas.html", "manifest.json"):
        assert (rel_path / fname).exists()

    # Verify Git commit author & Git tag
    tags_out = subprocess.check_output(
        ["git", "tag", "-l", "lfp/1.0.0+import.14"], cwd=str(data_dir), text=True
    ).strip()
    assert tags_out == "lfp/1.0.0+import.14"
    history = list_domain_git_history(data_dir, "lfp")
    assert history[0]["version"] == "1.0.0+import.14"
    assert history[0]["author"] == "alice-owner"

    # 6. Stale-baseline draft triggers 409, then auto-rebase onto 1.0.0+import.14 succeeds
    stale_import = client.post(
        "/api/v1/domains/lfp/drafts/import",
        headers=headers,
        json={
            "draft_id": "draft-stale-02",
            "title": "基于旧基线的不冲突增量",
            "baseline_version": "1.0.0+import.13",
            "import_mode": "subgraph_upsert",
            "upserts": {
                "entity_types": [
                    {
                        "code": "Egood002",
                        "name": "球形二次颗粒",
                        "definition": "球形团聚颗粒",
                        "parent": "Ece60171d74",
                        "iri": "urn:test:Egood002",
                        "module": "材料",
                        "audit_status": "正式采用；原始研究方法与结果直接支持",
                        "evidence": [
                            {
                                "source_id": "LFPP_1",
                                "location": "§2.1",
                                "quote": "Sand milling precedes spray drying.",
                            }
                        ],
                    }
                ]
            },
        },
    )
    assert stale_import.status_code == 201
    stale_release = client.post(
        "/api/v1/domains/lfp/drafts/draft-stale-02/approve-release",
        headers=headers,
        json={},
    )
    assert stale_release.status_code == 409

    rebase_resp = client.post(
        "/api/v1/domains/lfp/drafts/draft-stale-02/rebase",
        headers=headers,
    )
    assert rebase_resp.status_code == 200
    assert rebase_resp.json()["success"] is True
    assert rebase_resp.json()["updated_draft"]["baseline_version"] == "1.0.0+import.14"

    rebased_release = client.post(
        "/api/v1/domains/lfp/drafts/draft-stale-02/approve-release",
        headers=headers,
        json={"review_comment": "变基后发版"},
    )
    assert rebased_release.status_code == 200
    assert rebased_release.json()["version"] == "1.0.0+import.15"

    # 7. HTTP search, path explorer, QA, and maturity update endpoints
    mat_put = client.put(
        "/api/v1/domains/lfp/maturity/quality",
        headers=headers,
        json={"level": 2, "source_kind": "owner_confirmed", "note": "已人工核验"},
    )
    assert mat_put.status_code == 200
    assert mat_put.json()["cell"]["updated_by"] == "alice-owner"

    search_http = client.get("/api/v1/domains/lfp/search", params={"q": "砂磨"})
    assert search_http.status_code == 200
    assert any(h["code"] == "E3fb848bd92" for h in search_http.json()["hits"])

    paths_http = client.get(
        "/api/v1/domains/lfp/paths",
        params={"start_code": "E28ec1092f3", "target_code": "moisture"},
    )
    assert paths_http.status_code == 200
    assert paths_http.json()["paths"]

    qa_http = client.post(
        "/api/v1/domains/lfp/qa",
        json={"question": "暗物质浓度怎么检测？"},
    )
    assert qa_http.status_code == 200
    assert qa_http.json()["refused"] is True


def test_qa_engine_never_imports_governance_ast() -> None:
    qa_dir = Path(__file__).resolve().parents[1] / "workbench" / "qa_engine"
    py_files = sorted(qa_dir.glob("*.py"))
    assert py_files, "Expected Python files in qa_engine/"

    for py_file in py_files:
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert "governance" not in alias.name, (
                        f"{py_file.name} imports forbidden module {alias.name}"
                    )
            elif isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                assert "governance" not in mod, (
                    f"{py_file.name} imports from forbidden module {mod}"
                )


def test_fts5_search_paths_and_tbox_qa(tmp_path: Path) -> None:
    data_dir, _ = _setup_temp_data_repo(tmp_path)
    sqlite_path = get_sqlite_path(data_dir)
    bundle = _make_synthetic_lfp_bundle()

    # FTS5 trigram DOI lookup
    doi_hits = search_tbox(sqlite_path, bundle, "10.3390/esa3030014")
    assert any(h["code"] == "E28ec1092f3" for h in doi_hits)

    # 2-char CJK fallback lookup
    cjk_hits_1 = search_tbox(sqlite_path, bundle, "砂磨")
    assert any(h["code"] == "E3fb848bd92" and h["name"] == "砂磨" for h in cjk_hits_1)

    cjk_hits_2 = search_tbox(sqlite_path, bundle, "水分")
    assert any(h["code"] == "moisture" and h["name"] == "水分" for h in cjk_hits_2)

    # Inheritance-aware multi-hop path walk: 喷雾干燥 -> 工艺执行 -> 批次 -> 检测活动 -> 检测结果 -> 水分
    paths = find_relation_paths(
        bundle,
        start_code="E28ec1092f3",
        target_code="moisture",
        max_hops=5,
    )
    assert paths, "Expected multi-hop path from 喷雾干燥 to 水分"
    assert paths[0]["hops"] <= 5
    assert paths[0]["nodes"][-1]["code"] == "moisture"

    # TBox QA cited answer
    qa_ok = answer_tbox_question(sqlite_path, bundle, "喷雾干燥在10.3390/esa3030014中有什么依据？")
    assert qa_ok["refused"] is False
    assert qa_ok["mode"] == "deterministic_citation_synthesis"
    assert "[E28ec1092f3 @ 1.0.0+import.13 |" in qa_ok["answer"]
    assert qa_ok["citations"]

    # TBox QA strict refusal when zero evidence matches
    qa_refuse = answer_tbox_question(sqlite_path, bundle, "量子瞬移反应釜如何测定暗物质浓度？")
    assert qa_refuse["refused"] is True
    assert qa_refuse["mode"] == "refused_no_evidence"
    assert qa_refuse["citations"] == []


def test_stage_mapping_and_prompt_assembler() -> None:
    bundle = _make_synthetic_lfp_bundle()
    spec = _make_stage_spec("lfp")
    resolved = resolve_term_stages(bundle, spec)
    assert "process" in resolved["term_stages"]["E28ec1092f3"]
    assert "E167b10abc6" in resolved["shared_foundation_codes"]
    assert "characterize" in resolved["term_stages"]["moisture"]

    prompt = assemble_extraction_prompt(bundle, bundle.domain_rules)
    assert "磷酸铁锂" in prompt
    assert "数值角色区分设定值与实测值" in prompt
    assert "E28ec1092f3" in prompt
