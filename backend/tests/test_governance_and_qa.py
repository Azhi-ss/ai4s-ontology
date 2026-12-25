"""Tests for Governance, Plugin Host, API routes, Git tagging, AST decoupling, and QA Engine."""

from __future__ import annotations

import ast
import json
import platform
import re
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
            owners=["E1554a82299"],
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
    monkeypatch.setenv("WORKBENCH_OWNER", "alice-owner")
    monkeypatch.setenv("WORKBENCH_OWNER_EMAIL", "alice@example.com")
    monkeypatch.setenv("WORKBENCH_TRUST_ACTOR_HEADERS", "false")
    app = create_app(
        WorkbenchSettings(
            data_dir=data_dir,
            owner_name="alice-owner",
            owner_email="alice@example.com",
            trust_actor_headers=False,
        )
    )
    client = TestClient(app)
    headers = {"X-Actor-Name": "alice-owner", "X-Actor-Email": "alice@example.com"}
    spoof_headers = {"X-Actor-Name": "spoofed-attacker", "X-Actor-Email": "evil@example.com"}

    # 1. Gaps extraction covers split factual sources (`pending_expert_review` vs `in_graph_missing_anchor`)
    gaps_resp = client.get("/api/v1/domains/lfp/gaps")
    assert gaps_resp.status_code == 200
    gaps_data = gaps_resp.json()
    gap_types = {g["gap_type"] for g in gaps_data["gaps"]}
    assert "pending_expert_review" in gap_types
    assert "missing_source_file" in gap_types
    assert "historical_unconfirmed" in gap_types
    # v1_初版.json must be excluded
    assert all("v1不应被当作当前缺口" not in g["summary"] for g in gaps_data["gaps"])

    # 2. Proposal creation linked to gap
    target_gap = next(g for g in gaps_data["gaps"] if g["gap_type"] == "pending_expert_review")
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
        headers=spoof_headers,
        json={"comment": "命名不规范，驳回重提"},
    )
    assert rej_resp.status_code == 200
    assert rej_resp.json()["draft"]["status"] == "rejected"
    # trust_actor_headers=false must ignore spoofed X-Actor-Name and use server owner identity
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
                        "why_needed": "区分按粒径分级后的粉体颗粒与未分级原料粉体。",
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

    # Create an unrelated dirty draft artifact in data_dir to verify commit_paths_if_dirty isolation
    unrelated_dirty = data_dir / "domains" / "lfp" / "drafts" / "unrelated-dirty.txt"
    unrelated_dirty.write_text("do-not-commit-on-unrelated-release\n", encoding="utf-8")

    rel_resp = client.post(
        "/api/v1/domains/lfp/drafts/draft-good-01/approve-release",
        headers=spoof_headers,
        json={"review_comment": "准予发版"},
    )
    assert rel_resp.status_code == 200
    rel_data = rel_resp.json()
    assert rel_data["version"] == "1.0.0+import.14"
    assert rel_data["tag"] == "lfp/1.0.0+import.14"

    # Unrelated dirty file must remain untracked rather than swept by git add -A
    status_out = subprocess.check_output(
        ["git", "status", "--porcelain"], cwd=str(data_dir), text=True
    )
    assert "unrelated-dirty.txt" in status_out
    unrelated_dirty.unlink()

    # PATCH /drafts/{draft_id}/deprecations resolves full_snapshot pending_deprecations
    current_bundle_json = json.loads(
        (domain_dir(data_dir, "lfp") / "releases" / "1.0.0+import.14" / "bundle.json").read_text(
            encoding="utf-8"
        )
    )
    first_entity = current_bundle_json["entity_types"][0]
    full_import = client.post(
        "/api/v1/domains/lfp/drafts/import",
        headers=headers,
        json={
            "draft_id": "draft-full-reconcile",
            "title": "全量快照待对账",
            "baseline_version": "1.0.0+import.14",
            "import_mode": "full_snapshot",
            "upserts": {"entity_types": [first_entity]},
        },
    )
    assert full_import.status_code == 201
    full_payload = full_import.json()
    unmatched = full_payload["patch"]["unmatched_baseline_codes"]
    assert len(unmatched) > 0
    assert full_payload["gate_report"]["passed"] is False

    patch_dep = client.patch(
        "/api/v1/domains/lfp/drafts/draft-full-reconcile/deprecations",
        headers=headers,
        json={"decisions": {code: "retain" for code in unmatched}},
    )
    assert patch_dep.status_code == 200
    dep_data = patch_dep.json()
    assert dep_data["patch"]["pending_deprecations"] == []
    assert dep_data["gate_report"]["passed"] is True
    # Reject the temporary reconcile draft before continuing stale-baseline rebase test
    client.post(
        "/api/v1/domains/lfp/drafts/draft-full-reconcile/reject",
        headers=headers,
        json={"comment": "清理测试对账草稿"},
    )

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
                        "why_needed": "区分按粒径分级后的粉体颗粒与未分级原料粉体。",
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
    # Invalid source_kind or missing evidence_refs for owner_confirmed must fail with HTTP 422
    bad_mat_kind = client.put(
        "/api/v1/domains/lfp/maturity/quality",
        headers=headers,
        json={"level": 2, "source_kind": "rule_derived", "note": "非法来源", "evidence_refs": ["S0"]},
    )
    assert bad_mat_kind.status_code == 422

    bad_mat_ev = client.put(
        "/api/v1/domains/lfp/maturity/quality",
        headers=headers,
        json={"level": 2, "source_kind": "owner_confirmed", "note": "缺少证据", "evidence_refs": []},
    )
    assert bad_mat_ev.status_code == 422

    mat_put = client.put(
        "/api/v1/domains/lfp/maturity/quality",
        headers=spoof_headers,
        json={"level": 2, "source_kind": "owner_confirmed", "note": "已人工核验", "evidence_refs": ["S0"]},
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

    forbidden_literals = (
        "E43b6c32fad",
        "E1554a82299",
        "_STEM_GROUPS",
        "lfp",
        "alu",
        "steel",
    )

    for py_file in py_files:
        src = py_file.read_text(encoding="utf-8")
        tree = ast.parse(src, filename=str(py_file))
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
            elif isinstance(node, ast.Constant) and isinstance(node.value, str):
                for forbidden in forbidden_literals:
                    if forbidden.islower() and forbidden.isalpha():
                        hit = (
                            re.search(rf"(?<![a-z]){re.escape(forbidden)}(?![a-z])", node.value)
                            is not None
                        )
                    else:
                        hit = forbidden in node.value
                    assert not hit, (
                        f"{py_file.name} contains forbidden domain literal {forbidden!r}"
                    )


def test_fts5_search_paths_and_tbox_qa(tmp_path: Path, monkeypatch) -> None:
    data_dir, _ = _setup_temp_data_repo(tmp_path)
    sqlite_path = get_sqlite_path(data_dir)
    bundle = _make_synthetic_lfp_bundle()

    # Add a deprecated term and an ungrounded term (no evidence & no source_note)
    bundle_ext = bundle.model_copy(deep=True)
    bundle_ext.entity_types.append(
        EntityType(
            code="Edepr999",
            name="已废弃试验窑",
            definition="旧版废弃实体",
            parent="E167b10abc6",
            iri="urn:test:Edepr999",
            lifecycle_status="deprecated",
            audit_status="已废弃",
            source_note="OLD §1",
        )
    )
    bundle_ext.entity_types.append(
        EntityType(
            code="Eunground01",
            name="无据悬浮词项",
            definition="没有任何证据锚点和来源摘记",
            parent="E167b10abc6",
            iri="urn:test:Eunground01",
            audit_status="候选",
            source_note="",
            evidence=[],
        )
    )
    rebuild_fts_index(data_dir, "lfp", bundle_ext)

    # Deprecated term must be excluded from FTS5 search and QA
    assert not any(h["code"] == "Edepr999" for h in search_tbox(sqlite_path, bundle_ext, "已废弃试验窑"))
    qa_dep = answer_tbox_question(sqlite_path, bundle_ext, "已废弃试验窑有什么依据？")
    assert qa_dep["refused"] is True

    # Ungrounded term (no evidence / source_note) must trigger strict refusal without '| metadata]'
    qa_unground = answer_tbox_question(sqlite_path, bundle_ext, "无据悬浮词项是什么？")
    assert qa_unground["refused"] is True
    assert qa_unground["mode"] == "refused_no_evidence"
    assert "| metadata]" not in qa_unground["answer"]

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

    # LLM mock returning refusal must set refused=True
    class _MockResp:
        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict:
            return {
                "choices": [
                    {
                        "message": {
                            "content": "证据不足，无法回答该问题。"
                        }
                    }
                ]
            }

    import httpx

    monkeypatch.setattr(httpx, "post", lambda *args, **kwargs: _MockResp())
    qa_llm_refuse = answer_tbox_question(
        sqlite_path,
        bundle,
        "喷雾干燥在10.3390/esa3030014中有什么依据？",
        llm_config={
            "llm_base_url": "http://mock-llm.local/v1",
            "llm_api_key": "sk-test",
            "llm_model": "test-model",
        },
    )
    assert qa_llm_refuse["refused"] is True
    assert qa_llm_refuse["mode"] == "llm_refused_insufficient_evidence"

    # TBox QA strict refusal when zero evidence matches
    qa_refuse = answer_tbox_question(sqlite_path, bundle, "量子瞬移反应釜如何测定暗物质浓度？")
    assert qa_refuse["refused"] is True
    assert qa_refuse["mode"] == "refused_no_evidence"
    assert qa_refuse["citations"] == []


def test_cli_export_draft_html(tmp_path: Path) -> None:
    from workbench import cli
    from workbench.governance.store import write_draft_artifacts
    from workbench.meta_schema.models import TopicDraftBundle

    data_dir, _ = _setup_temp_data_repo(tmp_path)
    draft = TopicDraftBundle(
        draft_id="draft-cli-html",
        domain_id="lfp",
        title="CLI 草稿 HTML 导出",
        baseline_version="1.0.0+import.13",
        import_mode="subgraph_upsert",
        upserts={
            "entity_types": [
                {
                    "code": "Ecli001",
                    "name": "命令行测试词",
                    "parent": "E167b10abc6",
                    "iri": "urn:test:Ecli001",
                    "audit_status": "正式采用",
                    "source_note": "S0 §1",
                }
            ]
        },
    )
    write_draft_artifacts(data_dir, "lfp", draft)
    out_html = tmp_path / "draft_atlas.html"
    rc = cli.main(
        [
            "export-html",
            "--data-dir",
            str(data_dir),
            "--domain",
            "lfp",
            "--draft",
            "draft-cli-html",
            "--output",
            str(out_html),
        ]
    )
    assert rc == 0
    html_text = out_html.read_text(encoding="utf-8")
    assert "命令行测试词" in html_text
    assert not re.search(r"<script[^>]+src\s*=", html_text, re.IGNORECASE)
    assert not re.search(r"<link[^>]+href\s*=\s*['\"]https?://", html_text, re.IGNORECASE)
    assert "@import url(" not in html_text.lower()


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


def test_seatbelt_sandbox_escape_prevention(tmp_path: Path) -> None:
    import platform
    from workbench.qa_engine.sandbox import detect_sandbox_status, run_sandboxed_bash
    from workbench.qa_engine.sessions import create_session, get_session_dir

    data_dir, _ = _setup_temp_data_repo(tmp_path)
    repo_root = Path(__file__).resolve().parents[2]
    status = detect_sandbox_status()
    if platform.system().lower() == "darwin":
        assert status.available is True
        assert status.backend == "seatbelt"
    if not status.available:
        return

    sess = create_session(data_dir, domain_id="lfp", version="1.0.0+import.13")
    sdir = get_session_dir(data_dir, sess["session_id"])

    # Create a secret file to verify sandbox denies reading it
    secret_cfg = data_dir / ".workbench" / "llm_config.json"
    secret_cfg.parent.mkdir(parents=True, exist_ok=True)
    secret_cfg.write_text('{"api_key":"sk-hidden-sandbox-test"}\n', encoding="utf-8")

    # Allowed inside sandbox: read-only CLI query & writing to session_dir/notes.md
    ok_cli = run_sandboxed_bash(
        "python -m workbench.cli query domains",
        data_dir=data_dir,
        repo_root=repo_root,
        session_dir=sdir,
    )
    assert ok_cli.exit_code == 0
    assert '"id": "lfp"' in ok_cli.output

    ok_notes = run_sandboxed_bash(
        "echo 'session-note-ok' > notes.md && cat notes.md",
        data_dir=data_dir,
        repo_root=repo_root,
        session_dir=sdir,
    )
    assert ok_notes.exit_code == 0
    assert "session-note-ok" in ok_notes.output

    # Denied inside sandbox: host credentials, network, writing data_dir or .git
    pi_models = Path.home() / ".pi" / "agent" / "models.json"
    if pi_models.exists():
        bad_pi = run_sandboxed_bash(
            f"cat {pi_models}",
            data_dir=data_dir,
            repo_root=repo_root,
            session_dir=sdir,
        )
        assert bad_pi.exit_code != 0

    bad_cfg = run_sandboxed_bash(
        f"cat {secret_cfg}",
        data_dir=data_dir,
        repo_root=repo_root,
        session_dir=sdir,
    )
    assert bad_cfg.exit_code != 0
    assert "sk-hidden-sandbox-test" not in bad_cfg.output

    bad_net = run_sandboxed_bash(
        "curl -sI --max-time 2 https://example.com",
        data_dir=data_dir,
        repo_root=repo_root,
        session_dir=sdir,
    )
    assert bad_net.exit_code != 0

    bad_write_data = run_sandboxed_bash(
        f"touch {data_dir}/HACK.txt",
        data_dir=data_dir,
        repo_root=repo_root,
        session_dir=sdir,
    )
    assert bad_write_data.exit_code != 0
    assert not (data_dir / "HACK.txt").exists()

    bad_write_git = run_sandboxed_bash(
        f"touch {data_dir}/.git/HACK",
        data_dir=data_dir,
        repo_root=repo_root,
        session_dir=sdir,
    )
    assert bad_write_git.exit_code != 0
    assert not (data_dir / ".git" / "HACK").exists()

    # Docker command builder must isolate network, read-only data mount, and mask .workbench credentials/sessions
    from workbench.qa_engine.sandbox import build_docker_argv

    d_argv = build_docker_argv("echo ok", data_real=data_dir, repo_real=repo_root, sess_real=sdir)
    d_cmd = " ".join(d_argv)
    assert "--network none" in d_cmd
    assert "--read-only" in d_cmd
    assert any("destination=/data/.workbench,tmpfs-mode=000" in arg for arg in d_argv)


def test_agent_config_masking_and_streaming_tool_loop(tmp_path: Path, monkeypatch) -> None:
    import stat

    data_dir, _ = _setup_temp_data_repo(tmp_path)
    monkeypatch.setenv("ONTOLOGY_DATA_DIR", str(data_dir))
    monkeypatch.setenv("WORKBENCH_OWNER", "alice-owner")
    monkeypatch.setenv("WORKBENCH_OWNER_EMAIL", "alice@example.com")
    monkeypatch.delenv("ONTOLOGY_LLM_OFFLINE", raising=False)

    app = create_app(WorkbenchSettings(data_dir=data_dir))
    client = TestClient(app)

    # 1. Saving custom OpenAI key persists 0600 file and NEVER echoes secret in GET / PUT responses
    secret_val = "sk-super-secret-never-leak-987654"
    put_resp = client.put(
        "/api/v1/agent/config",
        json={
            "mode": "custom",
            "base_url": "https://mock-openai.local/v1",
            "model": "mock-gpt-tool",
            "api_key": secret_val,
        },
    )
    assert put_resp.status_code == 200
    assert secret_val not in put_resp.text
    put_json = put_resp.json()
    assert put_json["online"] is True
    assert put_json["mode"] == "custom"
    assert put_json["model"] == "mock-gpt-tool"
    assert put_json["has_api_key"] is True
    expected_sandbox = "seatbelt" if platform.system().lower() == "darwin" else "bwrap"
    assert put_json["sandbox"]["backend"] == expected_sandbox
    assert "api_key" not in put_json

    cfg_file = data_dir / ".workbench" / "llm_config.json"
    assert cfg_file.exists()
    assert stat.S_IMODE(cfg_file.stat().st_mode) == 0o600

    get_resp = client.get("/api/v1/agent/config")
    assert get_resp.status_code == 200
    assert secret_val not in get_resp.text

    # 2. Offline sandboxed bash deterministic fallback + session persistence + refusal
    with client.stream(
        "POST",
        "/api/v1/domains/lfp/agent/chat",
        json={
            "messages": [{"role": "user", "content": "喷雾干燥到砂磨有哪些允许关系路径？引用了哪些论文依据？"}],
            "version": "1.0.0+import.13",
            "module_id": "M2",
            "force_offline": True,
        },
    ) as stream_resp:
        assert stream_resp.status_code == 200
        body = "".join(stream_resp.iter_text())
    assert "event: tool_start" in body
    assert "workbench.cli query paths" in body
    assert "event: tool_end" in body
    assert "event: delta" in body
    assert "event: citations" in body
    assert "event: metrics" in body
    assert "E28ec1092f3" in body
    assert "E3fb848bd92" in body
    assert secret_val not in body

    with client.stream(
        "POST",
        "/api/v1/domains/lfp/agent/chat",
        json={
            "messages": [{"role": "user", "content": "暗物质超光速反应釜参数是什么？"}],
            "version": "1.0.0+import.13",
            "module_id": "M2",
            "force_offline": True,
        },
    ) as refuse_resp:
        assert refuse_resp.status_code == 200
        refuse_body = "".join(refuse_resp.iter_text())
    assert '"refused": true' in refuse_body

    # 3. Mocked Online FreeHand 2-round bash tool_calls -> role: tool -> SSE delta + transcript + import-draft
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    created_sess = client.post(
        "/api/v1/agent/sessions",
        json={"domain_id": "lfp", "version": "1.0.0+import.13", "module_id": "M2", "title": "FreeHand 实测会话"},
    ).json()["session"]
    sid = created_sess["session_id"]

    call_payloads: list[dict] = []
    auth_headers: list[str] = []
    server_mode = {"kind": "normal", "attempt": 0}

    class _FakeChatHandler(BaseHTTPRequestHandler):
        def log_message(self, *args: object) -> None:
            return None

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length") or 0)
            req_json = json.loads(self.rfile.read(length).decode("utf-8"))
            call_payloads.append(req_json)
            auth_headers.append(str(self.headers.get("Authorization") or ""))

            if server_mode["kind"] == "interrupt":
                server_mode["attempt"] += 1
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                if server_mode["attempt"] == 1:
                    self.wfile.write(
                        'data: {"choices":[{"delta":{"content":"部分流式结论 [E28ec1092f3 @ 1.0.0+import.13 | LFPP_1]"}}]}\n\n'.encode("utf-8")
                    )
                    self.wfile.flush()
                # Close stream abruptly without [DONE] or finish_reason
                return

            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            if len(call_payloads) == 1:
                args_str = json.dumps(
                    {
                        "command": "python -m workbench.cli query paths --domain lfp --start 喷雾干燥 --target 水分",
                        "description": "查询喷雾干燥到水分的允许关系路径",
                    },
                    ensure_ascii=False,
                )
                chunks = [
                    {"choices": [{"delta": {"tool_calls": [{"index": 0, "id": "call_bash_1", "type": "function", "function": {"name": "bash", "arguments": ""}}]}}]},
                    {"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {"arguments": args_str}}]}, "finish_reason": "tool_calls"}], "usage": {"prompt_tokens": 320, "completion_tokens": 45}},
                ]
            else:
                chunks = [
                    {"choices": [{"delta": {"content": "通过沙箱查证，从 [喷雾干燥 · E28ec1092f3] 可连通到 [水分 · moisture]，"}}]},
                    {"choices": [{"delta": {"content": "依据为 [E28ec1092f3 @ 1.0.0+import.13 | LFPP_1/10.3390/esa3030014]。"}, "finish_reason": "stop"}], "usage": {"prompt_tokens": 600, "prompt_tokens_details": {"cached_tokens": 250}, "completion_tokens": 80}},
                ]
            for ch in chunks:
                self.wfile.write(f"data: {json.dumps(ch, ensure_ascii=False)}\n\n".encode("utf-8"))
            self.wfile.write(b"data: [DONE]\n\n")
            self.wfile.flush()

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), _FakeChatHandler)
    fake_url = f"http://127.0.0.1:{httpd.server_address[1]}/v1"
    srv_thread = threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
    srv_thread.start()
    try:
        client.put(
            "/api/v1/agent/config",
            json={
                "mode": "custom",
                "base_url": fake_url,
                "model": "mock-gpt-tool",
                "api_key": secret_val,
            },
        )
        with client.stream(
            "POST",
            "/api/v1/domains/lfp/agent/chat",
            json={
                "messages": [{"role": "user", "content": "喷雾干燥如何连到水分？"}],
                "version": "1.0.0+import.13",
                "session_id": sid,
                "force_offline": False,
            },
        ) as online_resp:
            assert online_resp.status_code == 200
            online_body = "".join(online_resp.iter_text())

        assert len(call_payloads) == 2
        assert auth_headers[0] == f"Bearer {secret_val}"
        assert "<context>" in call_payloads[0]["messages"][1]["content"]
        assert any(m.get("role") == "tool" and m.get("tool_call_id") == "call_bash_1" for m in call_payloads[1]["messages"])
        assert '"mode": "online_freehand_bash"' in online_body
        assert '"description": "查询喷雾干燥到水分的允许关系路径"' in online_body
        assert '"bash_calls": 1' in online_body
        assert '"tokens_in": 920' in online_body
        assert '"cached_tokens": 250' in online_body
        assert "E28ec1092f3" in online_body
        assert secret_val not in online_body

        # Verify mid-stream interruption after delta emits clean done & persists turn instead of hanging UI
        server_mode["kind"] = "interrupt"
        with client.stream(
            "POST",
            "/api/v1/domains/lfp/agent/chat",
            json={
                "messages": [{"role": "user", "content": "测试流式中断恢复"}],
                "version": "1.0.0+import.13",
                "session_id": sid,
                "force_offline": False,
            },
        ) as intr_resp:
            assert intr_resp.status_code == 200
            intr_body = "".join(intr_resp.iter_text())
        assert "event: done" in intr_body
        assert '"mode": "online_freehand_bash_interrupted"' in intr_body
    finally:
        httpd.shutdown()
        httpd.server_close()

    # Session persistence + draft import from session workspace + session delete
    sess_detail = client.get(f"/api/v1/agent/sessions/{sid}").json()["session"]
    assert len(sess_detail["messages"]) == 4
    assert sess_detail["messages"][1]["metrics"]["bash_calls"] == 1

    draft_in_sess = data_dir / ".workbench" / "sessions" / sid / "draft-agent-proposal.json"
    draft_in_sess.write_text(
        json.dumps(
            {
                "draft_id": "draft-from-agent-session",
                "domain_id": "lfp",
                "title": "会话产出的增量草稿",
                "baseline_version": "1.0.0+import.13",
                "import_mode": "subgraph_upsert",
                "upserts": {
                    "entity_types": [
                        {
                            "code": "Esess001",
                            "name": "会商扩展粒子",
                            "parent": "Ece60171d74",
                            "iri": "urn:test:Esess001",
                            "audit_status": "正式采用",
                            "source_note": "S0 §1",
                        }
                    ]
                },
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    imported_resp = client.post(
        f"/api/v1/agent/sessions/{sid}/import-draft",
        json={"domain_id": "lfp", "filename": "draft-agent-proposal.json"},
    )
    assert imported_resp.status_code == 201
    assert imported_resp.json()["draft"]["draft_id"] == "draft-from-agent-session"

    del_resp = client.delete(f"/api/v1/agent/sessions/{sid}")
    assert del_resp.status_code == 200
    assert client.get(f"/api/v1/agent/sessions/{sid}").status_code == 404


def test_gap_deinflation_all_candidates_and_package_grouping(tmp_path: Path) -> None:
    from workbench.governance.maturity_gaps import count_actionable_gaps

    # 1. Domain with ONLY candidate terms (0 formal terms) collapses to 1 domain-level gap
    # and missing local source files group by reference package and are excluded from actionable_count.
    cand_bundle = OntologyBundle(
        domain_id="cand_domain",
        domain_name="全候选测试域",
        version="0.4",
        sha256="cand-sha",
        sources=[
            SourceRecord(
                id="S1",
                name="Paper 1",
                kind="research_article",
                local_file="papers/P1.pdf",
                reading_status="未核对",
            ),
            SourceRecord(
                id="S2",
                name="Paper 2",
                kind="research_article",
                local_file="papers/P2.pdf",
                reading_status="未核对",
            ),
            SourceRecord(
                id="S3",
                name="Standard 1",
                kind="standard",
                url="本地全文",
                reading_status="待补",
            ),
        ],
        entity_types=[
            EntityType(
                code=f"C_{i}",
                name=f"候选概念_{i}",
                definition="候选定义",
                iri=f"urn:cand:C_{i}",
                adoption_status="设计候选，未专家审定",
                audit_status="设计候选",
            )
            for i in range(12)
        ],
    )
    spec = StageMappingSpec(domain_id="cand_domain")
    ddir = tmp_path / "cand_domain"
    ddir.mkdir(parents=True, exist_ok=True)

    gaps = extract_factual_gaps(ddir, cand_bundle, spec, {})
    cand_gaps = [g for g in gaps if g.gap_type == "pending_expert_review"]
    src_gaps = [g for g in gaps if g.gap_type == "missing_source_file"]
    assert len(cand_gaps) == 1
    assert "全域未经专家审定" in cand_gaps[0].summary
    assert "12" in cand_gaps[0].summary
    assert len(src_gaps) == 2
    assert all("等待 04/05 参考资料包" in g.summary for g in src_gaps)
    assert count_actionable_gaps(gaps) == 1

    # 2. Domain with BOTH formal and candidate terms keeps per-term candidate breakdown,
    # while actionable_count still excludes missing_source_file and in_graph_missing_anchor.
    lfp_dir, _ = _setup_temp_data_repo(tmp_path / "mixed")
    lfp_bundle = _make_synthetic_lfp_bundle()
    lfp_gaps = extract_factual_gaps(
        domain_dir(lfp_dir, "lfp"),
        lfp_bundle,
        _make_stage_spec("lfp"),
        {},
    )
    assert any(g.target_code == "Ecandidate01" and g.gap_type == "pending_expert_review" for g in lfp_gaps)
    assert count_actionable_gaps(lfp_gaps) == sum(
        1
        for g in lfp_gaps
        if g.gap_type not in ("missing_source_file", "in_graph_missing_anchor")
        and g.confirmation_state == "unconfirmed"
    )


def test_cli_query_compact_inheritance_and_sandbox_truncation(tmp_path: Path) -> None:
    import io
    from contextlib import redirect_stdout
    from workbench import cli
    from workbench.qa_engine.sandbox import MAX_BASH_OUTPUT_BYTES, _truncate_utf8

    assert MAX_BASH_OUTPUT_BYTES <= 8192

    data_dir, _ = _setup_temp_data_repo(tmp_path)
    buf = io.StringIO()
    with redirect_stdout(buf):
        rc = cli.main(
            [
                "query",
                "detail",
                "--data-dir",
                str(data_dir),
                "--domain",
                "lfp",
                "--term",
                "喷雾干燥",
            ]
        )
    assert rc == 0
    raw = buf.getvalue().strip()
    # Compact single-line JSON by default
    assert "\n" not in raw
    parsed = json.loads(raw)
    assert parsed["found"] is True
    assert parsed["code"] == "E28ec1092f3"
    assert parsed["ancestors"]
    # Inherited relation from 工艺步骤 (implementsStep) must be surfaced directly with resolved name
    assert any(
        r["code"] == "implementsStep" and any("工艺步骤" in s for s in r["target"])
        for r in parsed["connected_relations"]
    )

    # Full mode expands indentation & extra fields
    buf_full = io.StringIO()
    with redirect_stdout(buf_full):
        rc_full = cli.main(
            [
                "query",
                "detail",
                "--data-dir",
                str(data_dir),
                "--domain",
                "lfp",
                "--term",
                "喷雾干燥",
                "--full",
            ]
        )
    assert rc_full == 0
    assert "\n" in buf_full.getvalue()

    # Sandbox truncation notice advises exact slicing and CLI query
    clipped, was_trunc = _truncate_utf8("x" * (MAX_BASH_OUTPUT_BYTES + 1200))
    assert was_trunc is True
    assert "workbench.cli query" in clipped
    assert "jq" in clipped


def test_cli_query_paths_detail_samples_and_no_s0_placeholder(tmp_path: Path) -> None:
    import io
    from contextlib import redirect_stdout
    from workbench import cli
    from workbench.qa_engine.offline_bash import load_bundle_citations

    data_dir, _ = _setup_temp_data_repo(tmp_path)
    ha_dir = domain_dir(data_dir, "lfp") / "history-audits"
    (ha_dir / "正文到图谱真实样例.json").write_text(
        json.dumps(
            {
                "domain": "lfp",
                "samples": [
                    {
                        "doi": "10.3390/esa3030014",
                        "location": "§2.1",
                        "quote": "Sand milling precedes spray drying of precursor slurry.",
                        "triples": [["喷雾干燥", "hasInput", "前驱体浆料"]],
                        "parameters": ["moisture"],
                    }
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    # 1. query detail exposes TBox layer/instance note, literature_samples, and schema-constraint annotation without S0 fake refs
    buf_detail = io.StringIO()
    with redirect_stdout(buf_detail):
        rc_d = cli.main(
            [
                "query",
                "detail",
                "--data-dir",
                str(data_dir),
                "--domain",
                "lfp",
                "--term",
                "喷雾干燥",
            ]
        )
    assert rc_d == 0
    det = json.loads(buf_detail.getvalue())
    assert "类型层" in det["layer"]
    assert "无实例" in det["instance_status"]
    assert det["literature_samples"]
    assert det["literature_samples"][0]["note"] == "文献样例，不是本体断言"
    assert det["literature_samples"][0]["doi"] == "10.3390/esa3030014"
    assert all(r.get("note") == "本体约束，不是事实" for r in det["connected_relations"])
    assert all(r.get("ref") != "S0" for r in det["connected_relations"])

    # 2. query samples filters by keyword
    buf_smp = io.StringIO()
    with redirect_stdout(buf_smp):
        rc_s = cli.main(
            [
                "query",
                "samples",
                "--data-dir",
                str(data_dir),
                "--domain",
                "lfp",
                "--q",
                "喷雾干燥",
            ]
        )
    assert rc_s == 0
    smp_data = json.loads(buf_smp.getvalue())
    assert smp_data["note"] == "文献样例，不是本体断言"
    assert smp_data["total"] == 1
    assert smp_data["samples"][0]["location"] == "§2.1"

    # 3. query paths separates recorded literature_sample paths from allowed_schema_relations (labeled "本体约束，不是事实", no S0)
    buf_paths = io.StringIO()
    with redirect_stdout(buf_paths):
        rc_p = cli.main(
            [
                "query",
                "paths",
                "--data-dir",
                str(data_dir),
                "--domain",
                "lfp",
                "--start",
                "喷雾干燥",
            ]
        )
    assert rc_p == 0
    p_data = json.loads(buf_paths.getvalue())
    assert any(p.get("layer") == "literature_sample" and p.get("note") == "文献样例，不是本体断言" for p in p_data["paths"])
    assert all(p.get("layer") != "schema_constraint" for p in p_data["paths"])
    assert p_data["allowed_schema_relations"]
    assert all(r["note"] == "本体约束，不是事实" for r in p_data["allowed_schema_relations"])

    # 4. load_bundle_citations skips project_design placeholder sources (S0)
    cites = load_bundle_citations(data_dir, ["E3792dae1dc", "E28ec1092f3"], "lfp")
    cited_codes = {c["code"] for c in cites}
    assert "E28ec1092f3" in cited_codes
    assert "E3792dae1dc" not in cited_codes
    assert all(c["source_id"] != "S0" for c in cites)


def test_suggested_questions_passthrough_and_sync_preservation(
    tmp_path: Path, monkeypatch
) -> None:
    data_dir, actor = _setup_temp_data_repo(tmp_path)
    monkeypatch.setenv("ONTOLOGY_DATA_DIR", str(data_dir))

    djson_path = domain_dir(data_dir, "lfp") / "domain.json"
    meta = json.loads(djson_path.read_text(encoding="utf-8"))
    curated = [
        "  前驱体喷雾干燥与高温烧结工序如何衔接关键控制参数？ ",
        "",
        "碳包覆工艺如何影响晶相结构与循环保持率？",
        "成品粉体的水分与磁性异物如何检测与判定质量？",
    ]
    meta["suggested_questions"] = curated
    djson_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")

    # Ensure sync_registry_for_domain preserves and normalizes suggested_questions
    sync_registry_for_domain(
        data_dir=data_dir,
        domain_id="lfp",
        display_name="磷酸铁锂（LFP）",
        owner=actor.name,
        head_version="1.0.0+import.13",
    )

    app = create_app(WorkbenchSettings(data_dir=data_dir))
    client = TestClient(app)

    expected = [
        "前驱体喷雾干燥与高温烧结工序如何衔接关键控制参数？",
        "碳包覆工艺如何影响晶相结构与循环保持率？",
        "成品粉体的水分与磁性异物如何检测与判定质量？",
    ]

    ctx_resp = client.get("/api/v1/context")
    assert ctx_resp.status_code == 200
    ctx_lfp = next(d for d in ctx_resp.json()["domains"] if d["id"] == "lfp")
    assert ctx_lfp["suggested_questions"] == expected

    dom_resp = client.get("/api/v1/domains")
    assert dom_resp.status_code == 200
    dom_lfp = next(d for d in dom_resp.json()["domains"] if d["id"] == "lfp")
    assert dom_lfp["suggested_questions"] == expected

    # Removing suggested_questions from domain.json must not retain stale registry.json values
    meta.pop("suggested_questions", None)
    djson_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    ctx_cleared = next(d for d in client.get("/api/v1/context").json()["domains"] if d["id"] == "lfp")
    assert ctx_cleared["suggested_questions"] == []

    sync_registry_for_domain(
        data_dir=data_dir,
        domain_id="lfp",
        display_name="磷酸铁锂（LFP）",
        owner=actor.name,
        head_version="1.0.0+import.13",
    )
    reg_raw = json.loads((data_dir / "registry.json").read_text(encoding="utf-8"))
    reg_lfp = next(d for d in reg_raw["domains"] if d["id"] == "lfp")
    assert "suggested_questions" not in reg_lfp
