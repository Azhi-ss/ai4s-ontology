"""Comprehensive contract-alignment tests for EXTRACTION-SPEC D1–D9, G01–G11, §4.2 mappers, corpus parsers, and §5.2 gap split."""

from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path
import zipfile

import pytest

from workbench.actor import ActorContext
from workbench.corpus.parsers import (
    parse_html_to_markdown,
    parse_jats_xml_to_markdown,
    parse_pdf_to_markdown,
)
from workbench.governance.git_repo import ensure_data_git_repo
from workbench.governance.maturity_gaps import count_actionable_gaps, extract_factual_gaps
from workbench.governance.release_service import (
    GateBlockedError,
    approve_and_release_draft,
    rebase_draft_to_head,
)
from workbench.governance.store import (
    init_sqlite_db,
    read_draft_artifacts,
    sync_registry_for_domain,
    write_literature_manifest,
    write_release_snapshot,
)
from workbench.meta_schema import (
    EntityType,
    EvidenceAnchor,
    LiteratureAlignmentManifest,
    LiteratureManifestEntry,
    OntologyBundle,
    OntologyPatch,
    ParameterDef,
    PatchEntry,
    PropertyDef,
    RelationType,
    SemanticReviewIssue,
    SourceRecord,
    StageMappingSpec,
    TopicDraftBundle,
    VerbatimAmbiguityError,
    classify_term_adoption,
    compute_patch,
    default_project_iri,
    evaluate_structural_gate,
    export_kg_ontology_1,
    locate_in_text_span,
    locate_quote_in_document,
    map_corpus_index_json_evidence,
    map_corpus_tsv_evidence,
    map_design_skill_evidence,
    map_modeling_notes_evidence,
    map_published_bundle_evidence,
    parse_structured_markdown,
    resolve_source_id_deterministic,
    synthesize_bundle_from_sources,
)
from workbench.plugin_host.bundle_importer import (
    import_draft_from_bytes,
    import_draft_from_path,
)


def _base_valid_bundle() -> OntologyBundle:
    return OntologyBundle(
        domain_id="alloy_test",
        domain_name="合金测试域",
        version="1.0.0",
        sha256="base-sha-0001",
        root_code="MaterialObj",
        domain_rules="所有数值区分设定值与实测值。",
        sources=[
            SourceRecord(
                id="S0",
                name="公共语义骨架",
                kind="project_design",
                reading_status="共性骨架",
            ),
            SourceRecord(
                id="P01",
                name="Test Alloy Study",
                kind="research_article",
                doi="10.1000/alloy.2026.01",
                reading_status="已读方法与结果章节",
                inclusion_status="included",
                code_number="P01",
                sha256="a" * 64,
                corpus_rel_path="raw/04/P01.xml",
                parsed_rel_path="domains/alloy_test/parsed/P01.md",
            ),
        ],
        entity_types=[
            EntityType(
                code="MaterialObj",
                name="材料对象",
                definition="用于工艺加工与检测的材料顶层对象。",
                parent=None,
                iri=default_project_iri("合金测试域", "MaterialObj"),
                module="对象",
                audit_status="项目公共语义骨架",
                adoption_status="项目设计",
            ),
            EntityType(
                code="CastBillet",
                name="铸坯",
                definition="熔炼铸造得到的铝合金铸坯。",
                parent="MaterialObj",
                iri=default_project_iri("合金测试域", "CastBillet"),
                module="材料",
                why_needed="区分铸态坯料与挤压材。",
                audit_status="正式采用",
                adoption_status="正式采用",
                evidence=[
                    EvidenceAnchor(
                        source_id="P01",
                        location="2.1 Materials ¶1",
                        quote="Commercial AA6063 cast billets were homogenized at 560 °C.",
                        modeling_reason="铸态原料输入对象",
                        quote_kind="verbatim_quote",
                        doi="10.1000/alloy.2026.01",
                    )
                ],
            ),
        ],
        relation_types=[
            RelationType(
                code="derivedFromBillet",
                name="源自铸坯",
                definition="关联下游制品与上游铸坯。",
                source=["CastBillet"],
                target=["MaterialObj"],
                iri=default_project_iri("合金测试域", "derivedFromBillet"),
                module="关系",
                audit_status="项目公共语义骨架",
            )
        ],
        properties=[
            PropertyDef(
                code="alloyDesignation",
                name="合金牌号",
                definition="标准铝合金牌号代码。",
                owners=["CastBillet"],
                datatype="xsd:string",
                iri=default_project_iri("合金测试域", "alloyDesignation"),
                module="属性",
                audit_status="项目公共语义骨架",
            )
        ],
        parameter_catalog=[
            ParameterDef(
                code="HomogenizationTemp",
                name="均匀化温度",
                definition="铸坯均匀化保温设定炉温。",
                units=["℃", "K"],
                owners=["CastBillet"],
                iri=default_project_iri("合金测试域", "HomogenizationTemp"),
                module="指标",
                audit_status="项目公共语义骨架",
            )
        ],
    )


# ---------------------------------------------------------------------------
# 1. EXTRACTION-SPEC §2.3 D1–D9 & §7 G01–G11 Unit Tests
# ---------------------------------------------------------------------------


def test_d1_and_g02_code_syntax_and_length() -> None:
    bundle = _base_valid_bundle()
    patch = OntologyPatch(domain_id="alloy_test", baseline_version="1.0.0")
    assert evaluate_structural_gate(bundle, patch, bundle).passed is True

    for invalid_code in ("A", "1StartsWithDigit", "bad-hyphen", "A" * 81, "中文Code"):
        bad = bundle.model_copy(deep=True)
        bad.entity_types.append(
            EntityType(
                code=invalid_code,
                name="非法编码实体",
                definition="用于测试 D1 与 G02 编码正则及长度。",
                parent="MaterialObj",
                audit_status="候选",
                source_note="test",
            )
        )
        rep = evaluate_structural_gate(bundle, patch, bad)
        assert rep.passed is False
        assert any(e.rule_id == "G02" and e.code == invalid_code for e in rep.errors)


def test_d2_and_g01_capacity_min_entity_and_2mb_limit() -> None:
    bundle = _base_valid_bundle()
    patch = OntologyPatch(domain_id="alloy_test", baseline_version="1.0.0")

    # 0 active entities -> G01 error
    no_ent = bundle.model_copy(deep=True)
    no_ent.entity_types = []
    no_ent.relation_types = []
    no_ent.properties = []
    no_ent.parameter_catalog = []
    rep0 = evaluate_structural_gate(None, patch, no_ent)
    assert rep0.passed is False
    assert any(e.rule_id == "G01" and "至少" in e.message for e in rep0.errors)

    # >1500 items in a group -> G01 error
    too_many = bundle.model_copy(deep=True)
    for idx in range(1501):
        too_many.parameter_catalog.append(
            ParameterDef(
                code=f"ParamExtra_{idx}",
                name=f"指标_{idx}",
                definition="测试容量上限。",
                units=["1"],
                audit_status="项目公共语义骨架",
            )
        )
    rep_many = evaluate_structural_gate(None, patch, too_many)
    assert rep_many.passed is False
    assert any(e.rule_id == "G01" and "1500" in e.message for e in rep_many.errors)

    # Wrong format header & >2 MB compact UTF-8 JSON -> G01 error
    huge_bundle = bundle.model_copy(deep=True)
    for idx in range(1100):
        huge_bundle.entity_types.append(
            EntityType(
                code=f"HugeEntity_{idx}",
                name=f"大体积实体_{idx}",
                definition="测" * 1900,
                parent="MaterialObj",
                audit_status="项目公共语义骨架",
            )
        )
    rep_huge = evaluate_structural_gate(
        None, patch, huge_bundle, raw_kg_payload={"format": "wrong-format-0"}
    )
    assert rep_huge.passed is False
    g01_msgs = [e.message for e in rep_huge.errors if e.rule_id == "G01"]
    assert any("kg-ontology-1" in m for m in g01_msgs)
    assert any("2 MB" in m for m in g01_msgs)


def test_d3_and_g01_g02_text_non_empty_and_length_limits() -> None:
    bundle = _base_valid_bundle()
    patch = OntologyPatch(domain_id="alloy_test", baseline_version="1.0.0")

    bad = bundle.model_copy(deep=True)
    bad.domain_name = "域" * 101
    bad.version = ""
    bad.domain_rules = "规" * 8001
    bad.entity_types.append(
        EntityType(
            code="EmptyDefEntity",
            name="名" * 101,
            definition="   ",
            parent="MaterialObj",
            source_note="注" * 2001,
            upstream_refs=["http://example.org/" + ("x" * 20005)],
            audit_status="候选",
        )
    )
    rep = evaluate_structural_gate(None, patch, bad)
    assert rep.passed is False
    assert sum(1 for e in rep.errors if e.rule_id == "G01") >= 2
    g02_fields = {e.details.get("field") for e in rep.errors if e.rule_id == "G02"}
    assert {"name", "definition", "source_note", "upstream_refs"}.issubset(g02_fields)
    assert any(e.rule_id == "G02" and "extraction_rules" in e.message for e in rep.errors)


def test_d4_and_g03_default_project_iri_and_uri_syntax() -> None:
    domain = "合金测试域"
    expected_prefix = "urn:kg:import:" + hashlib.sha256(domain.encode("utf-8")).hexdigest()[:16] + ":"
    assert default_project_iri(domain, "ExtrusionStep") == expected_prefix + "ExtrusionStep"

    # Missing IRI auto-fills deterministic project URN in converter & gate
    raw_kg = {
        "format": "kg-ontology-1",
        "domain": domain,
        "version": "0.1",
        "entity_types": [
            {
                "code": "ExtrusionStep",
                "name": "挤压工序",
                "definition": "将加热铸坯通过模具挤出成型材的工序。",
                "parent": None,
            }
        ],
    }
    synth = synthesize_bundle_from_sources("alloy_test", raw_kg)
    assert synth.entity_types[0].iri == expected_prefix + "ExtrusionStep"

    # Invalid IRI syntax or >1000 chars -> G03 error
    bad_iri_bundle = _base_valid_bundle()
    bad_iri_bundle.entity_types[1].iri = "not a valid uri with spaces"
    patch = OntologyPatch(domain_id="alloy_test", baseline_version="1.0.0")
    rep = evaluate_structural_gate(None, patch, bad_iri_bundle)
    assert rep.passed is False
    assert any(e.rule_id == "G03" and e.code == "CastBillet" for e in rep.errors)


def test_d5_and_g07_datatype_whitelist_and_multi_value_enum() -> None:
    bundle = _base_valid_bundle()
    patch = OntologyPatch(domain_id="alloy_test", baseline_version="1.0.0")

    # Multi-value enum and controlled-code pass
    ok_bundle = bundle.model_copy(deep=True)
    ok_bundle.properties[0].datatype = "enum:T5|T6|T651"
    ok_bundle.properties.append(
        PropertyDef(
            code="temperCode",
            name="状态代号",
            definition="热处理状态受控编码。",
            owners=["CastBillet"],
            datatype="controlled-code",
            audit_status="项目公共语义骨架",
        )
    )
    assert evaluate_structural_gate(None, patch, ok_bundle).passed is True

    # Single-value enum or arbitrary string fails G07
    for bad_dt in ("string", "xsd:float", "enum:SingleOnly", "enum:" + ("A|B|" * 140)):
        bad = bundle.model_copy(deep=True)
        bad.properties[0].datatype = bad_dt
        rep = evaluate_structural_gate(None, patch, bad)
        assert rep.passed is False
        assert any(e.rule_id == "G07" and e.code == "alloyDesignation" for e in rep.errors)


def test_d6_and_g07_parameter_units_bounds_and_dimensionless() -> None:
    bundle = _base_valid_bundle()
    patch = OntologyPatch(domain_id="alloy_test", baseline_version="1.0.0")

    # Dimensionless `"1"` passes
    ok_dimless = bundle.model_copy(deep=True)
    ok_dimless.parameter_catalog[0].units = ["1"]
    assert evaluate_structural_gate(None, patch, ok_dimless).passed is True

    # >20 units, blank unit, or >50-char unit fails G07
    for bad_units in ([], ["   "], ["u" * 51], [f"u{i}" for i in range(21)]):
        bad = bundle.model_copy(deep=True)
        bad.parameter_catalog[0].units = bad_units
        rep = evaluate_structural_gate(None, patch, bad)
        assert rep.passed is False
        assert any(e.rule_id == "G07" and e.code == "HomogenizationTemp" for e in rep.errors)


def test_d7_kg_ontology_1_optional_fields_roundtrip() -> None:
    bundle = _base_valid_bundle()
    projected = export_kg_ontology_1(bundle)
    assert projected["extraction_rules"] == "所有数值区分设定值与实测值。"
    assert projected["entity_types"][1]["module"] == "材料"
    # Parameter projection must NOT require `owners` while OntologyBundle preserves `owners`
    assert "owners" not in projected["parameter_catalog"][0]

    roundtripped = synthesize_bundle_from_sources("alloy_test", projected)
    assert roundtripped.domain_rules == bundle.domain_rules
    assert roundtripped.entity_types[1].module == "材料"


def test_d8_native_modeling_notes_directory_and_zip_import(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    actor = ActorContext(name="tester", email="tester@example.com")
    ensure_data_git_repo(data_dir, actor)
    init_sqlite_db(data_dir)

    baseline = _base_valid_bundle()
    write_release_snapshot(
        data_dir=data_dir,
        domain_id="alloy_test",
        version=baseline.version,
        bundle=baseline,
        ontology_json_dict=export_kg_ontology_1(baseline),
        domain_rules=baseline.domain_rules,
        atlas_html="<html></html>",
        manifest={"domain_id": "alloy_test", "version": baseline.version},
    )
    sync_registry_for_domain(data_dir, "alloy_test", "合金测试域", actor.name, baseline.version)

    # Create standard Studio delivery directory: ontology.json + modeling-notes.json + domain-rules.txt (NO HTML!)
    pkg_dir = tmp_path / "studio_pkg"
    pkg_dir.mkdir()
    (pkg_dir / "ontology.json").write_text(
        json.dumps(
            {
                "format": "kg-ontology-1",
                "domain": "合金测试域",
                "version": "1.1.0",
                "entity_types": [
                    {
                        "code": "AgingStep",
                        "name": "人工时效",
                        "definition": "挤压后在恒温炉中促进强化相析出的热处理步骤。",
                        "parent": "MaterialObj",
                        "module": "工序",
                    }
                ],
                "relation_types": [],
                "properties": [],
                "parameter_catalog": [],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (pkg_dir / "modeling-notes.json").write_text(
        json.dumps(
            {
                "scope": "覆盖挤压后人工时效工序增量",
                "competency_questions": ["人工时效与哪些强化相指标关联？"],
                "sources": [
                    {
                        "id": "S_LOCAL_1",
                        "name": "Aging Paper 2026",
                        "kind": "research_article",
                        "doi": "10.1000/alloy.2026.01",
                        "reading_status": "已读 2.2 节",
                    }
                ],
                "dimension_mapping": [
                    {
                        "source_id": "S_LOCAL_1",
                        "location": "Table 1",
                        "dimension": "时效状态",
                        "values": ["T5", "T6"],
                        "representation": "enum_property",
                        "target_code": "AgingStep",
                        "reason": "状态枚举映射验证",
                    }
                ],
                "terms": {
                    "AgingStep": {
                        "reason": "区分自然时效与人工时效热处理制度",
                        "status": "正式采用",
                        "source_kind": "research_article",
                        "evidence": [
                            {
                                "source_id": "S_LOCAL_1",
                                "location": "2.2 Aging ¶1",
                                "quote": "Artificial aging was performed at 175 °C for 8 h.",
                            }
                        ],
                    }
                },
                "open_questions": [],
                "assumptions": [],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (pkg_dir / "domain-rules.txt").write_text("人工时效必须记录保温温度与时间。\n", encoding="utf-8")

    res = import_draft_from_path(
        data_dir=data_dir,
        domain_id="alloy_test",
        source_path=pkg_dir,
        actor=actor,
        draft_id="draft-studio-dir",
    )
    assert res.gate_report.passed is True
    assert res.draft.domain_rules == "人工时效必须记录保温温度与时间。\n"
    assert res.draft.topic_description == "覆盖挤压后人工时效工序增量"
    upserted_aging = res.draft.upserts["entity_types"][0]
    assert upserted_aging["why_needed"] == "区分自然时效与人工时效热处理制度"
    assert upserted_aging["evidence"][0]["quote"] == "Artificial aging was performed at 175 °C for 8 h."
    assert upserted_aging["evidence"][0]["modeling_reason"] == "区分自然时效与人工时效热处理制度"

    # Also test ZIP upload containing broken dimension_mapping target_code -> G04 error
    bad_notes = json.loads((pkg_dir / "modeling-notes.json").read_text(encoding="utf-8"))
    bad_notes["dimension_mapping"][0]["target_code"] = "GhostNonExistentCode"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("ontology.json", (pkg_dir / "ontology.json").read_text(encoding="utf-8"))
        zf.writestr("modeling-notes.json", json.dumps(bad_notes, ensure_ascii=False))
        zf.writestr("domain-rules.txt", "规则")
    zip_res = import_draft_from_bytes(
        data_dir=data_dir,
        domain_id="alloy_test",
        filename="studio_bad.zip",
        content=buf.getvalue(),
        actor=actor,
        draft_id="draft-studio-bad-zip",
    )
    assert zip_res.gate_report.passed is False
    assert any(e.rule_id == "G04" and "GhostNonExistentCode" in e.message for e in zip_res.gate_report.errors)

    # §2.2 contract: modeling-notes.json must include required top-level fields (`scope`, `competency_questions`, `sources`, `terms`)
    # and `terms` keys MUST exist in THIS package (not merely inherited from baseline like `CastBillet`)
    baseline_key_notes = json.loads((pkg_dir / "modeling-notes.json").read_text(encoding="utf-8"))
    baseline_key_notes["scope"] = ""
    baseline_key_notes["terms"]["CastBillet"] = {
        "reason": "CastBillet 仅在 baseline 中，不在本导入包 ontology.json 中",
        "status": "正式采用",
        "source_kind": "research_article",
        "evidence": [{"source_id": "S_LOCAL_1", "location": "¶1", "quote": "Cast billet."}],
    }
    buf_notes = io.BytesIO()
    with zipfile.ZipFile(buf_notes, "w") as zf:
        zf.writestr("ontology.json", (pkg_dir / "ontology.json").read_text(encoding="utf-8"))
        zf.writestr("modeling-notes.json", json.dumps(baseline_key_notes, ensure_ascii=False))
    notes_res = import_draft_from_bytes(
        data_dir=data_dir,
        domain_id="alloy_test",
        filename="studio_bad_notes.zip",
        content=buf_notes.getvalue(),
        actor=actor,
        draft_id="draft-studio-bad-notes",
    )
    assert notes_res.gate_report.passed is False
    assert any(e.rule_id == "G04" and e.details.get("field") == "scope" for e in notes_res.gate_report.errors)
    assert any(e.rule_id == "G04" and e.code == "CastBillet" for e in notes_res.gate_report.errors)

    # G01 must block import (raising GateBlockedError and NOT persisting to drafts/) when `format` is missing or `entity_types` is empty
    bad_g01_pkg = tmp_path / "bad_g01_pkg"
    bad_g01_pkg.mkdir()
    (bad_g01_pkg / "ontology.json").write_text(
        json.dumps({"domain": "合金测试域", "version": "1.2.0", "entity_types": []}, ensure_ascii=False),
        encoding="utf-8",
    )
    with pytest.raises(GateBlockedError) as g01_exc:
        import_draft_from_path(
            data_dir=data_dir,
            domain_id="alloy_test",
            source_path=bad_g01_pkg,
            actor=actor,
            draft_id="draft-should-not-persist",
        )
    assert any(e.rule_id == "G01" and "kg-ontology-1" in e.message for e in g01_exc.value.gate_report.errors)
    assert any(e.rule_id == "G01" and "entity_types" in e.message for e in g01_exc.value.gate_report.errors)
    assert not (data_dir / "domains" / "alloy_test" / "drafts" / "draft-should-not-persist").exists()


def test_d9_source_record_and_evidence_anchor_role_compat_and_manifest_validation() -> None:
    anchor_from_role = EvidenceAnchor.model_validate(
        {
            "source_id": "P01",
            "location": "§3.1 ¶2",
            "quote": "Tensile strength reached 285 MPa.",
            "role": "作为拉伸性能检测输出指标",
            "quote_kind": "verbatim_quote",
        }
    )
    assert anchor_from_role.modeling_reason == "作为拉伸性能检测输出指标"
    assert anchor_from_role.role == "作为拉伸性能检测输出指标"

    # English adoption status tokens (`candidate` / `skeleton` / `deprecated`) classify accurately
    assert classify_term_adoption(EntityType(code="CandEn", name="候选", definition="d", adoption_status="candidate")) == "candidate"
    assert classify_term_adoption(EntityType(code="SkelEn", name="骨架", definition="d", adoption_status="skeleton")) == "skeleton"
    assert classify_term_adoption(EntityType(code="DepEn", name="废弃", definition="d", adoption_status="deprecated")) == "deprecated"

    # Excluded manifest entry must require exclusion_reason and parsed_rel_path=None
    with pytest.raises(ValueError, match="exclusion_reason"):
        LiteratureManifestEntry(
            source_id="EX1",
            code_number="PMC999",
            doi="10.1000/ex.1",
            inclusion_status="excluded_pending_review",
            exclusion_reason=None,
            sha256="b" * 64,
            corpus_rel_path="raw/04/PMC999.xml",
            parsed_rel_path=None,
            title="Excluded Paper",
            kind="research_article",
            reading_status="初筛排除",
        )
    with pytest.raises(ValueError, match="parsed_rel_path"):
        LiteratureManifestEntry(
            source_id="EX1",
            code_number="PMC999",
            doi="10.1000/ex.1",
            inclusion_status="excluded_pending_review",
            exclusion_reason="纯数值模拟无试验",
            sha256="b" * 64,
            corpus_rel_path="raw/04/PMC999.xml",
            parsed_rel_path="domains/alu/parsed/EX1.md",
            title="Excluded Paper",
            kind="research_article",
            reading_status="初筛排除",
        )


# ---------------------------------------------------------------------------
# 2. Verbatim Gate G09 (§5.1–§5.2), G04 Excluded Block, and G11 Hook Tests
# ---------------------------------------------------------------------------


def test_g09_four_normalizations_location_backfill_downgrade_and_g11_hook(tmp_path: Path) -> None:
    sample_md = """# Sample Paper

## 2. Experimental Procedure

### 2.3. Preparation of the LiFePO4/C Composite

[¶1] Commercial LiFePO₄ precursor (≥ 99.5 \\% purity, particle size 1.2–2.5 µm) was calcina-
ted at $700^{\\circ}\\mathrm{C}$ under “high‐purity” Ar/H₂ flow.

[¶2] Ambiguous value $10\\,\\%$ and another $10\\%$ appear in the same block.

## 3. Results

[¶1] Discharge capacity reached 158.4 mAh g−1 at 0.1 C.
"""
    doc = parse_structured_markdown(sample_md, source_id="P01")

    # ① NFKC (LiFePO₄ -> LiFePO4, µ -> μ) + ③ Hyphen/quote + PDF linebreak hyphen (calcina-\nted -> calcinated) + ④ TeX (700^{\circ}\mathrm{C} -> 700 ℃)
    hit = locate_quote_in_document(
        doc,
        'Commercial LiFePO4 precursor (≥ 99.5 % purity, particle size 1.2-2.5 μm) was calcinated at 700 °C under "high-purity" Ar/H2 flow.',
    )
    assert hit is not None
    assert hit.location == "2.3. Preparation of the LiFePO4/C Composite ¶1"

    # ② Forbidden cross-heading concatenation must NOT match
    cross_heading = locate_quote_in_document(
        doc,
        "another 10% appear in the same block. Discharge capacity reached 158.4 mAh g-1",
    )
    assert cross_heading is None

    # ④ Ambiguous formula projection (`10\,\%` vs `10%` both projecting to `10%`) must raise VerbatimAmbiguityError
    with pytest.raises(VerbatimAmbiguityError):
        locate_in_text_span(doc.blocks[1].text, "10%")

    # End-to-end draft submission with G09 backfill + auto-downgrade + G04 excluded block + G11 hook
    data_dir = tmp_path / "g09_data"
    actor = ActorContext(name="owner", email="owner@example.com")
    ensure_data_git_repo(data_dir, actor)
    init_sqlite_db(data_dir)

    baseline = _base_valid_bundle()
    write_release_snapshot(
        data_dir=data_dir,
        domain_id="alloy_test",
        version=baseline.version,
        bundle=baseline,
        ontology_json_dict=export_kg_ontology_1(baseline),
        domain_rules=baseline.domain_rules,
        atlas_html="<html></html>",
        manifest={"domain_id": "alloy_test", "version": baseline.version},
    )
    sync_registry_for_domain(data_dir, "alloy_test", "合金测试域", actor.name, baseline.version)

    parsed_file = data_dir / "domains" / "alloy_test" / "parsed" / "P01.md"
    parsed_file.parent.mkdir(parents=True, exist_ok=True)
    parsed_file.write_text(sample_md, encoding="utf-8")

    manifest = LiteratureAlignmentManifest(
        domain_id="alloy_test",
        baseline_version="1.0.0",
        generated_at="2026-12-09T00:00:00+00:00",
        summary={"included": 1, "excluded_pending_review": 1, "unaligned": 0, "unreadable_scan": 0},
        entries=[
            LiteratureManifestEntry(
                source_id="P01",
                code_number="P01",
                doi="10.1000/alloy.2026.01",
                inclusion_status="included",
                sha256="a" * 64,
                corpus_rel_path="raw/04/P01.xml",
                parsed_rel_path="domains/alloy_test/parsed/P01.md",
                title="Sample Paper",
                kind="research_article",
                reading_status="已读全文实验与结果章节",
            ),
            LiteratureManifestEntry(
                source_id="P_EXCL",
                code_number="PMC_EXCL",
                doi="10.1000/excl.2026.99",
                inclusion_status="excluded_pending_review",
                exclusion_reason="纯有限元模拟无工艺实验",
                sha256="c" * 64,
                corpus_rel_path="raw/04/候选排除待复核/PMC_EXCL.xml",
                parsed_rel_path=None,
                title="Excluded FEM Paper",
                kind="research_article",
                reading_status="初筛排除",
            ),
        ],
    )
    write_literature_manifest(data_dir, "alloy_test", manifest)

    draft_payload = {
        "draft_id": "draft-g09-verify",
        "title": "G09 逐字门禁与反查 location 验证",
        "baseline_version": "1.0.0",
        "upserts": {
            "entity_types": [
                {
                    "code": "CalcinationStep",
                    "name": "高温煅烧",
                    "definition": "在惰性还原气氛下高温煅烧合成复合正极粉体的步骤。",
                    "parent": "MaterialObj",
                    "audit_status": "正式采用",
                    "evidence": [
                        {
                            "source_id": "P01",
                            "location": "",
                            "quote": "Discharge capacity reached 158.4 mAh g-1 at 0.1 C.",
                            "modeling_reason": "煅烧产物容量表征验证",
                        }
                    ],
                },
                {
                    "code": "ParaphrasedStep",
                    "name": "意译工序",
                    "definition": "引句非原文连续子串，应被 G09 自动降为待专家审定候选。",
                    "parent": "MaterialObj",
                    "audit_status": "正式采用",
                    "evidence": [
                        {
                            "source_id": "P01",
                            "location": "2.3",
                            "quote": "The precursor was heated to seven hundred degrees Celsius in argon.",
                            "modeling_reason": "人工改写句测试降级",
                        }
                    ],
                },
            ]
        },
    }
    draft_path = tmp_path / "draft_g09.json"
    draft_path.write_text(json.dumps(draft_payload, ensure_ascii=False), encoding="utf-8")
    res = import_draft_from_path(data_dir, "alloy_test", draft_path, actor)
    assert res.gate_report.passed is True
    assert res.gate_report.downgraded_codes == ["ParaphrasedStep"]
    assert any(w.rule_id == "G09" and w.code == "ParaphrasedStep" for w in res.gate_report.warnings)

    saved_draft, _saved_patch, _saved_gate = read_draft_artifacts(
        data_dir, "alloy_test", "draft-g09-verify"
    )
    by_code = {e["code"]: e for e in saved_draft.upserts["entity_types"]}
    # CalcinationStep matched verbatim -> stayed formal AND back-filled exact `3. Results ¶1` location!
    assert by_code["CalcinationStep"]["evidence"][0]["location"] == "3. Results ¶1"
    assert classify_term_adoption(EntityType.model_validate(by_code["CalcinationStep"])) == "formal"
    # ParaphrasedStep missed verbatim -> persisted as `candidate` ('待专家审定')!
    assert classify_term_adoption(EntityType.model_validate(by_code["ParaphrasedStep"])) == "candidate"
    assert "待专家审定" in by_code["ParaphrasedStep"]["audit_status"]

    # Unresolved empty source_id, missing modeling_reason, or quote_kind=="source_summary" on new formal draft auto-downgrades to candidate (NOT G04 error)
    downgrade_cases_draft = TopicDraftBundle(
        draft_id="draft-g08-downgrade-cases",
        domain_id="alloy_test",
        title="G08/G09 自动降级边界验证",
        baseline_version="1.0.0",
        upserts={
            "entity_types": [
                {
                    "code": "UnresolvedSrcTerm",
                    "name": "未消歧来源词项",
                    "definition": "source_id 为空且无法唯一反查时应降级为候选而非报 G04 阻断错误。",
                    "parent": "MaterialObj",
                    "audit_status": "正式采用",
                    "evidence": [
                        {
                            "source_id": "",
                            "location": "¶1",
                            "quote": "Quote not present in any included document.",
                            "modeling_reason": "测试未消歧来源降级",
                        }
                    ],
                },
                {
                    "code": "SummaryKindInNewDraft",
                    "name": "新草稿禁摘要词项",
                    "definition": "新草稿正式词项使用 source_summary 必须被 G08 自动降为候选。",
                    "parent": "MaterialObj",
                    "audit_status": "正式采用",
                    "evidence": [
                        {
                            "source_id": "P01",
                            "location": "3. Results ¶1",
                            "quote": "Discharge capacity reached 158.4 mAh g−1 at 0.1 C.",
                            "modeling_reason": "测试 quote_kind 约束",
                            "quote_kind": "source_summary",
                        }
                    ],
                },
                {
                    "code": "MissingReasonTerm",
                    "name": "缺建模理由词项",
                    "definition": "缺少 modeling_reason 的正式词项必须被 G08 自动降为候选。",
                    "parent": "MaterialObj",
                    "audit_status": "正式采用",
                    "evidence": [
                        {
                            "source_id": "P01",
                            "location": "3. Results ¶1",
                            "quote": "Discharge capacity reached 158.4 mAh g−1 at 0.1 C.",
                            "modeling_reason": "",
                        }
                    ],
                },
            ]
        },
    )
    p_dg, m_dg = compute_patch(baseline, downgrade_cases_draft)
    rep_dg = evaluate_structural_gate(
        baseline,
        p_dg,
        m_dg,
        literature_manifest=manifest,
        parsed_docs={"P01": doc},
    )
    assert rep_dg.passed is True
    assert set(rep_dg.downgraded_codes) == {
        "UnresolvedSrcTerm",
        "SummaryKindInNewDraft",
        "MissingReasonTerm",
    }

    # Citing excluded source P_EXCL -> G04 hard error
    excl_draft = TopicDraftBundle(
        draft_id="draft-excl-block",
        domain_id="alloy_test",
        title="引用排除文献阻断测试",
        baseline_version="1.0.0",
        upserts={
            "entity_types": [
                {
                    "code": "BadExcludedTerm",
                    "name": "误引排除项",
                    "definition": "引用候选排除待复核文献必须阻断。",
                    "parent": "MaterialObj",
                    "audit_status": "候选",
                    "evidence": [{"source_id": "P_EXCL", "location": "¶1", "quote": "simulated"}],
                }
            ]
        },
    )
    p_excl, m_excl = compute_patch(baseline, excl_draft)
    rep_excl = evaluate_structural_gate(
        baseline,
        p_excl,
        m_excl,
        literature_manifest=manifest,
        parsed_docs={"P01": doc},
    )
    assert rep_excl.passed is False
    assert any(e.rule_id == "G04" and e.code == "BadExcludedTerm" for e in rep_excl.errors)

    # Reserved G11 SemanticReviewer hook emits advisory warning without blocking `passed`
    class _MockReviewer:
        def review(self, _base, _patch, _merged):
            return [
                SemanticReviewIssue(
                    code="CalcinationStep",
                    message="建议核查煅烧与预烧步骤粒度边界。",
                    review_status="待人工复核",
                )
            ]

    p_ok, m_ok = compute_patch(baseline, saved_draft)
    rep_g11 = evaluate_structural_gate(
        baseline,
        p_ok,
        m_ok,
        literature_manifest=manifest,
        parsed_docs={"P01": doc},
        semantic_reviewer=_MockReviewer(),
    )
    assert rep_g11.passed is True
    assert any(
        w.rule_id == "G11"
        and w.code == "CalcinationStep"
        and w.details.get("review_status") == "待人工复核"
        for w in rep_g11.warnings
    )


# ---------------------------------------------------------------------------
# 3. Four Evidence Format Mappers (§4.2 ①–④) & §4.3 Source Resolution Tests
# ---------------------------------------------------------------------------


def test_four_evidence_format_mappers_and_source_resolution() -> None:
    doc1 = parse_structured_markdown(
        "# Paper 1\n\n## 2.1 Synthesis\n\n[¶1] Spray drying produced spherical LFP/C granules.\n",
        source_id="SRC_A",
    )
    doc2 = parse_structured_markdown(
        "# Paper 2\n\n## 3.2 Microstructure\n\n[¶1] Tap density increased to 1.45 g cm-3.\n[¶2] Shared boilerplate sentence.\n",
        source_id="SRC_B",
    )
    doc1_dup = parse_structured_markdown(
        "# Paper 1\n\n## 2.1 Synthesis\n\n[¶1] Spray drying produced spherical LFP/C granules.\n[¶2] Shared boilerplate sentence.\n",
        source_id="SRC_A",
    )
    manifest = LiteratureAlignmentManifest(
        domain_id="lfp_test",
        baseline_version="1.0.0",
        generated_at="2026-12-09T00:00:00+00:00",
        entries=[
            LiteratureManifestEntry(
                source_id="SRC_A",
                code_number="PMC1001",
                doi="10.1000/lfp.a",
                inclusion_status="included",
                sha256="1" * 64,
                corpus_rel_path="raw/05/正式计入全文/PMC1001.xml",
                parsed_rel_path="domains/lfp_test/parsed/SRC_A.md",
                title="Spray Drying LFP",
                kind="research_article",
                reading_status="已读 2.1 节",
            ),
            LiteratureManifestEntry(
                source_id="SRC_B",
                code_number="PMC1002",
                doi="10.1000/lfp.b",
                inclusion_status="included",
                sha256="2" * 64,
                corpus_rel_path="raw/05/正式计入全文/PMC1002.xml",
                parsed_rel_path="domains/lfp_test/parsed/SRC_B.md",
                title="Tap Density LFP",
                kind="research_article",
                reading_status="已读 3.2 节",
            ),
        ],
    )
    parsed_docs = {"SRC_A": doc1_dup, "SRC_B": doc2}

    # §4.3: Unique fulltext quote hit resolves SRC_A; ambiguous multi-paper hit returns None (no guessing!)
    assert (
        resolve_source_id_deterministic(
            manifest=manifest,
            parsed_docs=parsed_docs,
            quote="Spray drying produced spherical LFP/C granules.",
        )
        == "SRC_A"
    )
    assert (
        resolve_source_id_deterministic(
            manifest=manifest,
            parsed_docs=parsed_docs,
            quote="Shared boilerplate sentence.",
        )
        is None
    )

    # Format ①: domain-ontology-design output
    m1 = map_design_skill_evidence(
        [
            {
                "code": "SprayDrying",
                "quote": "Spray drying produced spherical LFP/C granules.",
                "modeling_reason": "前驱体造粒核心工序",
            }
        ],
        slot_source_id="SRC_A",
        manifest=manifest,
        parsed_docs={"SRC_A": doc1},
    )
    assert m1["SprayDrying"][0].source_id == "SRC_A"
    assert m1["SprayDrying"][0].location == "2.1 Synthesis ¶1"
    assert m1["SprayDrying"][0].modeling_reason == "前驱体造粒核心工序"
    assert m1["SprayDrying"][0].quote_kind == "verbatim_quote"

    # Format ②: modeling-notes.json (temporary local S1 -> aligned to domain SRC_B via DOI + coarse location refined)
    srcs2, m2, _meta2 = map_modeling_notes_evidence(
        {
            "sources": [
                {
                    "id": "S1",
                    "name": "Tap Density LFP",
                    "kind": "research_article",
                    "doi": "https://doi.org/10.1000/LFP.B",
                    "reading_status": "已读 3.2 节",
                }
            ],
            "terms": {
                "TapDensity": {
                    "reason": "粉体振实密度质量指标",
                    "status": "正式采用",
                    "evidence": [
                        {
                            "source_id": "S1",
                            "location": "3.2 Microstructure",
                            "quote": "Tap density increased to 1.45 g cm-3.",
                        }
                    ],
                }
            },
        },
        manifest=manifest,
        parsed_docs=parsed_docs,
    )
    assert srcs2[0].id == "SRC_B"
    assert m2["TapDensity"][0].source_id == "SRC_B"
    assert m2["TapDensity"][0].location == "3.2 Microstructure ¶1"
    assert m2["TapDensity"][0].modeling_reason == "粉体振实密度质量指标"

    # Format ③: published bundle.json (summary fallback / S0 -> source_summary; verbatim hit -> verbatim_quote)
    m3_summary = map_published_bundle_evidence(
        "区分热处理路线与执行",
        [{"source_id": "E01", "location": "§2", "quote": "两条热处理路线具有不同奥氏体化温度。"}],
        default_quote_kind="source_summary",
    )
    assert m3_summary[0].quote_kind == "source_summary"
    assert m3_summary[0].modeling_reason == "区分热处理路线与执行"

    m3_lfp = map_published_bundle_evidence(
        "造粒工序依据",
        [
            {"source_id": "S0", "location": "method", "quote": "项目骨架"},
            {"source_id": "SRC_A", "location": "", "quote": "Spray drying produced spherical LFP/C granules."},
        ],
        parsed_docs=parsed_docs,
    )
    assert m3_lfp[0].quote_kind == "source_summary"
    assert m3_lfp[1].quote_kind == "verbatim_quote"
    assert m3_lfp[1].location == "2.1 Synthesis ¶1"

    # Format ④-A: 6-column TSV (`领域实体_角色与原句复核.tsv`)
    tsv_sample = (
        "实体类型\t依据类型\t正式来源\t定位\t连续原文片段\t正文中该对象或工序的角色\n"
        "喷雾干燥\t原始研究\t10.1000/lfp.a\t2.1 Synthesis\tSpray drying produced spherical LFP/C granules.\t制粉造粒工序。\n"
    )
    m4_tsv = map_corpus_tsv_evidence(
        tsv_sample,
        manifest=manifest,
        parsed_docs=parsed_docs,
        name_to_code={"喷雾干燥": "SprayDrying"},
    )
    assert m4_tsv["SprayDrying"][0].source_id == "SRC_A"
    assert m4_tsv["SprayDrying"][0].location == "2.1 Synthesis ¶1"
    assert m4_tsv["SprayDrying"][0].modeling_reason == "制粉造粒工序。"

    # Format ④-B: `正式论文证据索引.json`
    m4_json = map_corpus_index_json_evidence(
        {
            "articles": [
                {
                    "doi": "10.1000/lfp.b",
                    "local_file": "正式计入全文/PMC1002.xml",
                    "evidence": [
                        {
                            "term": "振实密度",
                            "section": "3.2 Microstructure",
                            "quote": "Tap density increased to 1.45 g cm-3.",
                            "boundary": "测量对象为烧结后LFP/C粉体。",
                        }
                    ],
                }
            ]
        },
        manifest=manifest,
        parsed_docs=parsed_docs,
        name_to_code={"振实密度": "TapDensity"},
    )
    assert m4_json["TapDensity"][0].source_id == "SRC_B"
    assert m4_json["TapDensity"][0].location == "3.2 Microstructure ¶1"
    assert m4_json["TapDensity"][0].modeling_reason == "测量对象为烧结后LFP/C粉体。"


# ---------------------------------------------------------------------------
# 4. Corpus Parsers (JATS XML, HTML, Scanned PDF) & §5.2 Split Gaps Tests
# ---------------------------------------------------------------------------


def test_jats_xml_html_and_scanned_pdf_parsers(tmp_path: Path) -> None:
    xml_file = tmp_path / "sample.xml"
    xml_file.write_text(
        """<?xml version="1.0" encoding="UTF-8"?>
<article>
  <front>
    <article-meta>
      <article-id pub-id-type="doi">10.1000/jats.test</article-id>
      <title-group><article-title>JATS Alloy Test Title</article-title></title-group>
      <abstract><p>First abstract paragraph.</p></abstract>
    </article-meta>
  </front>
  <body>
    <sec>
      <label>2.</label>
      <title>Materials and Methods</title>
      <p>Paragraph one with <alternatives><math>750 °C</math><tex-math>750^\\circ C</tex-math></alternatives>.</p>
      <p>Paragraph two of methods.</p>
      <table-wrap><label>Table 1.</label><caption><p>Alloy composition</p></caption>
        <table><tr><th>Al</th><td>Bal.</td></tr></table>
      </table-wrap>
    </sec>
  </body>
  <back>
    <ref-list><ref><mixed-citation>Should not appear in body Markdown</mixed-citation></ref></ref-list>
  </back>
</article>""",
        encoding="utf-8",
    )
    md_xml, ttl = parse_jats_xml_to_markdown(xml_file)
    assert ttl == "JATS Alloy Test Title"
    assert "## Abstract" in md_xml
    assert "## 2. Materials and Methods" in md_xml
    assert "[¶1] Paragraph one with 750 °C." in md_xml
    assert "[¶2] Paragraph two of methods." in md_xml
    assert "[Table 1] Alloy composition" in md_xml
    assert "Should not appear in body Markdown" not in md_xml

    html_file = tmp_path / "handbook.html"
    html_file.write_text(
        "<html><head><title>Extrusion Guide</title><script>var x=1;</script></head>"
        "<body><h3>DIRECT EXTRUSION</h3><p>Ram pushes billet through die.</p></body></html>",
        encoding="utf-8",
    )
    md_html, h_ttl = parse_html_to_markdown(html_file)
    assert h_ttl == "Extrusion Guide"
    assert "## DIRECT EXTRUSION" in md_html
    assert "[¶1] Ram pushes billet through die." in md_html

    # Minimal synthetic 1-page blank PDF in tmp_path -> pdftotext extracts 0 chars -> marked unreadable scan!
    blank_pdf = tmp_path / "synthetic_blank_scan.pdf"
    blank_pdf.write_bytes(
        b"%PDF-1.4\n"
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n"
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n"
        b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] >> endobj\n"
        b"xref\n0 4\n"
        b"0000000000 65535 f \n"
        b"0000000009 00000 n \n"
        b"0000000058 00000 n \n"
        b"0000000115 00000 n \n"
        b"trailer << /Size 4 /Root 1 0 R >>\n"
        b"startxref\n188\n%%EOF\n"
    )
    pdf_res = parse_pdf_to_markdown(blank_pdf)
    assert pdf_res.readable is False
    assert pdf_res.markdown is None
    assert "扫描件" in (pdf_res.unreadable_reason or "")


def test_review_regressions_compound_hyphen_excluded_doi_rebase_and_closure_release(
    tmp_path: Path,
) -> None:
    # 1. PDF line-break hyphenation preserves real hyphenated compounds (`solid-\nstate`, `co-\nprecipitation`)
    compound_md = (
        "# Paper\n\n## 2. Synthesis\n\n"
        "[¶1] LiFePO4 was synthesized via a solid-\nstate reaction following co-\nprecipitation at $700^{\\circ}\\mathrm{C}$.\n"
    )
    compound_doc = parse_structured_markdown(compound_md, source_id="P01")
    hit_compound = locate_quote_in_document(
        compound_doc,
        "LiFePO4 was synthesized via a solid-state reaction following co-precipitation at 700 °C.",
    )
    assert hit_compound is not None
    assert hit_compound.location == "2. Synthesis ¶1"

    # 2. Setup temp domain with baseline, manifest (1 included P01 + 1 excluded P_EXCL), and parsed P01
    data_dir = tmp_path / "reg_data"
    actor = ActorContext(name="owner", email="owner@example.com")
    ensure_data_git_repo(data_dir, actor)
    init_sqlite_db(data_dir)
    baseline = _base_valid_bundle()
    write_release_snapshot(
        data_dir=data_dir,
        domain_id="alloy_test",
        version=baseline.version,
        bundle=baseline,
        ontology_json_dict=export_kg_ontology_1(baseline),
        domain_rules=baseline.domain_rules,
        atlas_html="<html></html>",
        manifest={"domain_id": "alloy_test", "version": baseline.version},
    )
    sync_registry_for_domain(data_dir, "alloy_test", "合金测试域", actor.name, baseline.version)

    parsed_file = data_dir / "domains" / "alloy_test" / "parsed" / "P01.md"
    parsed_file.parent.mkdir(parents=True, exist_ok=True)
    parsed_file.write_text(compound_md, encoding="utf-8")

    manifest = LiteratureAlignmentManifest(
        domain_id="alloy_test",
        baseline_version="1.0.0",
        generated_at="2026-12-09T00:00:00+00:00",
        summary={"included": 1, "excluded_pending_review": 1, "unaligned": 0, "unreadable_scan": 0},
        entries=[
            LiteratureManifestEntry(
                source_id="P01",
                code_number="P01",
                doi="10.1000/alloy.2026.01",
                inclusion_status="included",
                sha256="a" * 64,
                corpus_rel_path="raw/04/P01.xml",
                parsed_rel_path="domains/alloy_test/parsed/P01.md",
                title="Sample Paper",
                kind="research_article",
                reading_status="已读 2 节",
            ),
            LiteratureManifestEntry(
                source_id="P_EXCL",
                code_number="PMC_EXCL",
                doi="10.1000/excl.2026.99",
                inclusion_status="excluded_pending_review",
                exclusion_reason="纯模拟无试验",
                sha256="c" * 64,
                corpus_rel_path="raw/04/候选排除待复核/PMC_EXCL.xml",
                parsed_rel_path=None,
                title="Excluded Paper",
                kind="research_article",
                reading_status="初筛排除",
            ),
        ],
    )
    write_literature_manifest(data_dir, "alloy_test", manifest)

    # 3. Excluded paper cited via local source_id `S_LOCAL_EXCL` + excluded DOI on a candidate term MUST fail G04
    stealth_excl = TopicDraftBundle(
        draft_id="draft-stealth-excl",
        domain_id="alloy_test",
        title="隐式本地号引用排除文献测试",
        baseline_version="1.0.0",
        sources=[
            SourceRecord(
                id="S_LOCAL_EXCL",
                name="Local Alias For Excluded Paper",
                doi="https://doi.org/10.1000/excl.2026.99",
                reading_status="初筛",
            )
        ],
        upserts={
            "entity_types": [
                {
                    "code": "StealthCandidate",
                    "name": "隐式排除候选词",
                    "definition": "即便候选词项通过局部 source_id 引用排除文献 DOI 也必须被 G04 阻断。",
                    "parent": "MaterialObj",
                    "adoption_status": "candidate",
                    "evidence": [
                        {
                            "source_id": "S_LOCAL_EXCL",
                            "location": "¶1",
                            "quote": "excluded quote",
                            "modeling_reason": "测试排除拦截",
                        }
                    ],
                }
            ]
        },
    )
    p_st, m_st = compute_patch(baseline, stealth_excl)
    rep_st = evaluate_structural_gate(
        baseline,
        p_st,
        m_st,
        literature_manifest=manifest,
        parsed_docs={"P01": compound_doc},
    )
    assert rep_st.passed is False
    assert any(e.rule_id == "G04" and e.code == "StealthCandidate" for e in rep_st.errors)

    # 4. Studio package including unchanged baseline parent `MaterialObj` in `ontology.json` + `modeling-notes.terms`
    #    passes G04 across import, rebase, AND approve_and_release_draft; while missing `reason`/`status`/`source_kind` fails G04
    bad_term_notes = {
        "scope": "测试 terms 必填子字段",
        "competency_questions": ["CQ1"],
        "sources": [{"id": "P01", "name": "Sample Paper", "kind": "research_article", "reading_status": "已读"}],
        "terms": {
            "SolidStateStep": {
                "reason": "",
                "status": "",
                "source_kind": "",
                "evidence": [{"source_id": "P01", "location": "2. Synthesis ¶1", "quote": "solid-state reaction"}],
            }
        },
    }
    bad_notes_draft = TopicDraftBundle(
        draft_id="draft-bad-term-fields",
        domain_id="alloy_test",
        title="terms 子字段缺失校验",
        baseline_version="1.0.0",
        modeling_notes=bad_term_notes,
        upserts={
            "entity_types": [
                {
                    "code": "SolidStateStep",
                    "name": "固相反应步骤",
                    "definition": "高温固相合成反应工序。",
                    "parent": "MaterialObj",
                    "adoption_status": "candidate",
                    "source_note": "P01",
                }
            ]
        },
    )
    p_bn, m_bn = compute_patch(baseline, bad_notes_draft)
    rep_bn = evaluate_structural_gate(
        baseline,
        p_bn,
        m_bn,
        package_codes=bad_notes_draft.declared_upserted_codes(),
        modeling_notes=bad_term_notes,
    )
    assert rep_bn.passed is False
    bn_fields = {e.details.get("field") for e in rep_bn.errors if e.rule_id == "G04"}
    assert {"reason", "status", "source_kind"}.issubset(bn_fields)

    # Now create two drafts on baseline 1.0.0:
    # - draft_a: Studio package containing unchanged parent `MaterialObj` + new `SolidStateStep` -> release as 1.0.1
    # - draft_b: Draft on 1.0.0 with unverified summary quote -> rebase onto 1.0.1 -> G09 downgrade persisted -> release as 1.0.2!
    studio_pkg = tmp_path / "studio_closure_pkg"
    studio_pkg.mkdir()
    (studio_pkg / "ontology.json").write_text(
        json.dumps(
            {
                "format": "kg-ontology-1",
                "domain": "合金测试域",
                "version": "1.0.1",
                "entity_types": [
                    export_kg_ontology_1(baseline)["entity_types"][0],  # unchanged parent `MaterialObj`
                    {
                        "code": "SolidStateStep",
                        "name": "固相合成工序",
                        "definition": "经共沉淀前驱体高温固相反应合成正极材料。",
                        "parent": "MaterialObj",
                        "module": "工序",
                    },
                ],
                "relation_types": [],
                "properties": [],
                "parameter_catalog": [],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (studio_pkg / "modeling-notes.json").write_text(
        json.dumps(
            {
                "scope": "覆盖固相合成工序",
                "competency_questions": ["固相合成工序包含哪些热处理条件？"],
                "sources": [
                    {
                        "id": "P01",
                        "name": "Sample Paper",
                        "kind": "research_article",
                        "doi": "10.1000/alloy.2026.01",
                        "reading_status": "已读 2 节",
                    }
                ],
                "terms": {
                    "MaterialObj": {
                        "reason": "复用公共语义骨架顶层对象保持父子闭合",
                        "status": "项目公共语义骨架",
                        "source_kind": "project_design",
                        "evidence": [{"source_id": "S0", "location": "骨架", "quote": "公共语义骨架顶层对象"}],
                    },
                    "SolidStateStep": {
                        "reason": "承载共沉淀后的高温固相合成反应步骤",
                        "status": "正式采用",
                        "source_kind": "research_article",
                        "evidence": [
                            {
                                "source_id": "P01",
                                "location": "2. Synthesis",
                                "quote": "LiFePO4 was synthesized via a solid-state reaction following co-precipitation at 700 °C.",
                            }
                        ],
                    },
                },
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    import_a = import_draft_from_path(
        data_dir, "alloy_test", studio_pkg, actor, draft_id="draft-closure-a"
    )
    assert import_a.gate_report.passed is True

    draft_b_path = tmp_path / "draft_b_rebase.json"
    draft_b_path.write_text(
        json.dumps(
            {
                "draft_id": "draft-rebase-b",
                "title": "变基保留 G09 降级状态验证",
                "baseline_version": "1.0.0",
                "upserts": {
                    "entity_types": [
                        {
                            "code": "RebasedDowngradedTerm",
                            "name": "变基降级候选实体",
                            "definition": "变基后仍须持久化 G09 自动降级后的候选状态，确保后续可正常批准发版。",
                            "parent": "MaterialObj",
                            "audit_status": "正式采用",
                            "evidence": [
                                {
                                    "source_id": "P01",
                                    "location": "2. Synthesis",
                                    "quote": "Non-verbatim summary sentence about solid state synthesis.",
                                    "modeling_reason": "测试变基降级持久化",
                                }
                            ],
                        }
                    ]
                },
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    import_draft_from_path(data_dir, "alloy_test", draft_b_path, actor)

    # Release draft_a -> advances HEAD to 1.0.1 (validates unchanged `MaterialObj` in `modeling-notes.terms` passes release G04!)
    rel_a = approve_and_release_draft(
        data_dir, "alloy_test", "draft-closure-a", actor, new_version="1.0.1", review_comment="放行 A"
    )
    assert rel_a["version"] == "1.0.1"

    # Rebase draft_b onto 1.0.1 and release as 1.0.2!
    rb_res = rebase_draft_to_head(data_dir, "alloy_test", "draft-rebase-b", actor)
    assert rb_res.success is True
    assert rb_res.gate_report is not None and rb_res.gate_report.passed is True
    rel_b = approve_and_release_draft(
        data_dir, "alloy_test", "draft-rebase-b", actor, new_version="1.0.2", review_comment="放行变基草稿 B"
    )
    assert rel_b["version"] == "1.0.2"


def test_gap_split_in_graph_missing_anchor_never_mixed_into_pending_expert_review(
    tmp_path: Path,
) -> None:
    bundle = _base_valid_bundle()
    # Add 1 formal term with only `source_summary` evidence, 1 formal term with no evidence, and 2 candidate terms
    bundle.entity_types.extend(
        [
            EntityType(
                code="FormalSummaryOnly",
                name="仅摘要正式项",
                definition="已有来源摘要但尚无逐字原文引句的正式词项。",
                parent="MaterialObj",
                audit_status="正式采用",
                evidence=[
                    EvidenceAnchor(
                        source_id="P01",
                        location="§2",
                        quote="中文阅读概括说明而非原文连续句。",
                        quote_kind="source_summary",
                    )
                ],
            ),
            EntityType(
                code="FormalNoAnchor",
                name="缺锚点正式项",
                definition="无证据锚点的存量正式词项。",
                parent="MaterialObj",
                audit_status="正式采用",
                source_note="历史说明",
                evidence=[],
            ),
            EntityType(
                code="CandidateTermA",
                name="待审定候选A",
                definition="设计候选条目A。",
                parent="MaterialObj",
                audit_status="设计候选，待审",
            ),
            EntityType(
                code="CandidateTermB",
                name="待审定候选B",
                definition="门禁自动降级候选条目B。",
                parent="MaterialObj",
                audit_status="待专家审定（G09自动降级：未命中）",
            ),
        ]
    )
    gaps = extract_factual_gaps(tmp_path, bundle, StageMappingSpec(domain_id="alloy_test"))
    pending = [g for g in gaps if g.gap_type == "pending_expert_review"]
    missing_anchor = [g for g in gaps if g.gap_type == "in_graph_missing_anchor"]

    assert {g.target_code for g in pending} == {"CandidateTermA", "CandidateTermB"}
    assert {g.target_code for g in missing_anchor} == {"FormalSummaryOnly", "FormalNoAnchor"}
    # Strictly disjoint and `in_graph_missing_anchor` is NOT counted in actionable expert-review count
    assert not ({g.target_code for g in pending} & {g.target_code for g in missing_anchor})
    assert count_actionable_gaps(gaps) == 2


def test_review_seam_fixes_coarse_annotator_backfill_g09_local_sid_and_4th_domain(
    tmp_path: Path,
) -> None:
    from workbench.corpus.manifest_builder import build_domain_corpus_artifacts
    from workbench.corpus.release_annotator import annotate_release_evidence
    from workbench.governance.store import sync_registry_for_domain

    data_dir = tmp_path / "data"
    corpus_dir = tmp_path / "corpus"
    corpus_dir.mkdir()
    actor = ActorContext(name="tester", email="tester@example.com")
    ensure_data_git_repo(data_dir, actor)
    init_sqlite_db(data_dir)

    # 1. Dynamic 4th domain ("ceramic_test") with coarse page location ("物理第2页") in published release
    bundle = _base_valid_bundle()
    bundle.entity_types[1].evidence[0].location = "物理第2页"
    write_release_snapshot(
        data_dir=data_dir,
        domain_id="alloy_test",
        version=bundle.version,
        bundle=bundle,
        ontology_json_dict=export_kg_ontology_1(bundle),
        domain_rules=bundle.domain_rules,
        atlas_html="<html></html>",
        manifest={"domain_id": "alloy_test", "version": bundle.version},
    )
    sync_registry_for_domain(
        data_dir=data_dir,
        domain_id="alloy_test",
        display_name="合金测试域",
        owner=actor.name,
        head_version=bundle.version,
    )

    # Generic corpus builder must work for non-hardcoded 4th domain ("alloy_test") without ValueError
    gen_manifest = build_domain_corpus_artifacts("alloy_test", corpus_dir, data_dir)
    assert gen_manifest.domain_id == "alloy_test"

    # Write a parsed markdown with paragraph-level heading ("## 物理第2页 ¶3") and run release_annotator
    parsed_md_rel = "domains/alloy_test/parsed/P01.md"
    parsed_md_path = data_dir / parsed_md_rel
    parsed_md_path.parent.mkdir(parents=True, exist_ok=True)
    parsed_md_path.write_text(
        "# Alloy Paper\n\n## 物理第2页 ¶3\n\nCommercial AA6063 cast billets were homogenized at 560 °C. Cast billet homogenization at 560 °C for 6 h dissolves dendritic segregation.\n",
        encoding="utf-8",
    )
    manifest = LiteratureAlignmentManifest(
        domain_id="alloy_test",
        baseline_version="1.0.0",
        generated_at="2026-12-10T00:00:00Z",
        summary={"included": 1},
        entries=[
            LiteratureManifestEntry(
                source_id="P01",
                code_number="P01",
                doi="10.1000/alloy.2026.01",
                inclusion_status="included",
                sha256="a" * 64,
                corpus_rel_path="alloy_test/p01.pdf",
                parsed_rel_path=parsed_md_rel,
                title="Alloy Homogenization Study",
                kind="research_article",
                reading_status="已读",
                readable=True,
            )
        ],
    )
    write_literature_manifest(data_dir, "alloy_test", manifest)

    ann = annotate_release_evidence(data_dir, "alloy_test")
    cast_anc = next(a for a in ann["anchors"] if a["term_code"] == "CastBillet")
    assert cast_anc["quote_kind"] == "verbatim_quote"
    assert cast_anc["resolved_location"] == "物理第2页 ¶3"

    # 2. Studio package with empty `location` in `modeling-notes.json` must backfill from `parsed_docs` and pass G04
    pkg_dir = tmp_path / "studio_empty_loc"
    pkg_dir.mkdir()
    (pkg_dir / "ontology.json").write_text(
        json.dumps(
            {
                "format": "kg-ontology-1",
                "domain": "合金测试域",
                "version": "1.1.0",
                "entity_types": [
                    {
                        "code": "HomogenizedBillet",
                        "name": "均匀化铸棒",
                        "definition": "经 560 °C 保温消除枝晶偏析的铸棒。",
                        "parent": "MaterialObj",
                        "adoption_status": "adopted",
                    }
                ],
                "relation_types": [],
                "properties": [],
                "parameter_catalog": [],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (pkg_dir / "modeling-notes.json").write_text(
        json.dumps(
            {
                "scope": "均匀化铸棒增量",
                "competency_questions": ["如何区分铸态与均匀化铸棒？"],
                "sources": [
                    {
                        "id": "S1",
                        "name": "Alloy Homogenization Study",
                        "kind": "research_article",
                        "doi": "10.1000/alloy.2026.01",
                        "reading_status": "全文精读",
                    }
                ],
                "terms": {
                    "HomogenizedBillet": {
                        "reason": "承载均匀化处理后棒材状态",
                        "status": "正式采用",
                        "source_kind": "文献原文支撑",
                        "evidence": [
                            {
                                "source_id": "S1",
                                "location": "",
                                "quote": "Cast billet homogenization at 560 °C for 6 h dissolves dendritic segregation.",
                            }
                        ],
                    }
                },
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    imp_res = import_draft_from_path(data_dir, "alloy_test", pkg_dir, actor, draft_id="draft-backfill-loc")
    assert imp_res.gate_report.passed is True
    assert imp_res.gate_report.downgraded_codes == []
    assert (
        imp_res.draft.modeling_notes["terms"]["HomogenizedBillet"]["evidence"][0]["location"]
        == "物理第2页 ¶3"
    )

    # 3. Direct TopicDraftBundle using local `S_LOCAL_P01` with `included` DOI passes G09 without false downgrade
    local_sid_draft = TopicDraftBundle(
        draft_id="draft-local-sid-g09",
        domain_id="alloy_test",
        title="局部 source_id 对齐 G09 测试",
        baseline_version="1.0.0",
        sources=[
            SourceRecord(
                id="S_LOCAL_P01",
                name="Alloy Homogenization Study",
                kind="research_article",
                doi="https://doi.org/10.1000/alloy.2026.01",
                reading_status="已读",
            )
        ],
        upserts={
            "entity_types": [
                {
                    "code": "DendriticFreeBillet",
                    "name": "无偏析铸棒",
                    "definition": "消除枝晶偏析后的铸棒。",
                    "parent": "MaterialObj",
                    "audit_status": "正式采用",
                    "evidence": [
                        {
                            "source_id": "S_LOCAL_P01",
                            "location": "",
                            "quote": "Cast billet homogenization at 560 °C for 6 h dissolves dendritic segregation.",
                            "modeling_reason": "测试局部临时号 DOI 对齐",
                        }
                    ],
                }
            ]
        },
    )
    p_ls, m_ls = compute_patch(bundle, local_sid_draft)
    doc_p01 = parse_structured_markdown(parsed_md_path.read_text(encoding="utf-8"), source_id="P01")
    rep_ls = evaluate_structural_gate(
        bundle,
        p_ls,
        m_ls,
        literature_manifest=manifest,
        parsed_docs={"P01": doc_p01},
    )
    assert rep_ls.passed is True
    assert rep_ls.downgraded_codes == []
    df_ent = next(e for e in m_ls.entity_types if e.code == "DendriticFreeBillet")
    assert df_ent.evidence[0].location == "物理第2页 ¶3"
