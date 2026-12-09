"""Comprehensive tests for Meta-Schema converters, diff/rebase engine, structural gate, and offline HTML compiler."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from workbench.meta_schema import (
    EvidenceAnchor,
    OntologyBundle,
    OntologyPatch,
    PatchEntry,
    SourceRecord,
    TopicDraftBundle,
    bundle_to_atlas_html_payload,
    compile_offline_atlas_html,
    compute_canonical_sha256,
    compute_patch,
    evaluate_structural_gate,
    export_kg_ontology_1,
    extract_html_ontology_data,
    rebase_draft,
    synthesize_bundle_from_sources,
)

FIXTURE_DIR = Path(__file__).parent / "fixtures" / "synthetic_domain"


@pytest.fixture()
def ceramics_sources() -> tuple[dict, dict, str]:
    release = json.loads((FIXTURE_DIR / "release_ontology.json").read_text(encoding="utf-8"))
    html_text = (FIXTURE_DIR / "exhibit.html").read_text(encoding="utf-8")
    html_data = extract_html_ontology_data(html_text)
    domain_rules = (FIXTURE_DIR / "domain_rules.txt").read_text(encoding="utf-8")
    return release, html_data, domain_rules


@pytest.fixture()
def ceramics_bundle(ceramics_sources: tuple[dict, dict, str]) -> OntologyBundle:
    release, html_data, domain_rules = ceramics_sources
    return synthesize_bundle_from_sources(
        domain_id="ceramics_demo",
        release_ontology=release,
        html_data=html_data,
        domain_rules=domain_rules,
    )


# ---------------------------------------------------------------------------
# 1. Converter & Lossless Projection Tests
# ---------------------------------------------------------------------------


def test_converter_round_trip_exact_release_equality(
    ceramics_sources: tuple[dict, dict, str],
    ceramics_bundle: OntologyBundle,
) -> None:
    release, _html_data, domain_rules = ceramics_sources

    assert ceramics_bundle.domain_id == "ceramics_demo"
    assert ceramics_bundle.version == "1.0.0"
    assert ceramics_bundle.sha256 == release["sha256"]
    assert ceramics_bundle.root_code == "CeramicMaterial"
    assert len(ceramics_bundle.entity_types) == 6
    assert len(ceramics_bundle.relation_types) == 2
    assert len(ceramics_bundle.properties) == 2
    assert len(ceramics_bundle.parameter_catalog) == 2
    assert len(ceramics_bundle.sources) == 2
    assert ceramics_bundle.domain_rules == domain_rules
    assert ceramics_bundle.entity_types[0].emmo_refs == ["EMMO:Material"]
    assert ceramics_bundle.entity_types[0].display_id == "C01"

    projected = export_kg_ontology_1(ceramics_bundle)
    # D7: KgOntology1 now projects optional `module` on terms and `extraction_rules` at top level
    assert projected["extraction_rules"] == domain_rules
    assert projected["entity_types"][0]["module"] == ceramics_bundle.entity_types[0].module
    projected_core = {k: v for k, v in projected.items() if k != "extraction_rules"}
    for group in ("entity_types", "relation_types", "properties", "parameter_catalog"):
        projected_core[group] = [
            {k: v for k, v in item.items() if k != "module"} for item in projected_core[group]
        ]
    assert projected_core == release


def test_converter_include_deprecated_flag(ceramics_bundle: OntologyBundle) -> None:
    ceramics_bundle.entity_types[1].lifecycle_status = "deprecated"
    active_only = export_kg_ontology_1(ceramics_bundle, include_deprecated=False)
    with_dep = export_kg_ontology_1(ceramics_bundle, include_deprecated=True)

    assert len(active_only["entity_types"]) == 5
    assert len(with_dep["entity_types"]) == 6


def test_converter_design_ontology_synthesis_and_parameter_default_module() -> None:
    release = {
        "version": "0.4",
        "sha256": "syn-design-sha",
        "format": "kg-ontology-1",
        "domain": "合成设计域",
        "entity_types": [
            {
                "code": "Sample",
                "name": "样品",
                "definition": "被测陶瓷试样。",
                "parent": None,
                "iri": "urn:syn:Sample",
                "source_note": "E01",
                "adoption_status": "设计候选",
                "upstream_refs": [],
            }
        ],
        "relation_types": [],
        "properties": [],
        "parameter_catalog": [
            {
                "code": "FlexuralStrength",
                "name": "抗弯强度",
                "definition": "三点弯曲断裂强度。",
                "units": ["MPa"],
                "iri": "urn:syn:param/FlexuralStrength",
                "source_note": "V04S01",
                "adoption_status": "设计候选",
                "upstream_refs": [],
            }
        ],
    }
    design = {
        "evidence": {
            "E01": {
                "document_id": "Handbook-A",
                "doi": "10.0000/hbk.1",
                "source_file": "hbk.pdf",
                "locators": ["Sec 2.1"],
                "reading_summary": "Sample preparation standard.",
            }
        },
        "source_evidence_v03": {
            "V03S01": {
                "source_title": "Test Method v03",
                "url": "https://example.invalid/v03",
                "original_file": "v03.pdf",
                "design_need": "Reference protocol",
            }
        },
        "source_evidence_v04": {
            "V04S01": {
                "title": "ASTM Bending Standard",
                "edition": "2024",
                "clause_or_section": "Clause 7.2",
                "design_reason": "Defines three-point flexure units.",
            }
        },
        "classes": [
            {
                "id": "C001",
                "code": "Sample",
                "module": "表征样品",
                "why_needed": "Distinguish specimen from batch.",
                "evidence_refs": ["E01"],
                "status": "设计候选",
            }
        ],
        "parameter_definitions_v04": [
            {
                "code": "FlexuralStrength",
                "why_needed": "Key mechanical property.",
                "evidence_refs": ["V04S01"],
                "source_status": "full_text",
            }
        ],
        "constraints": [{"id": "Q01", "title": "Units required", "rule": "All parameters need units."}],
        "constraints_v04": [{"id": "V04Q01", "rule": "Flexure specimen geometry must be logged."}],
    }

    bundle = synthesize_bundle_from_sources(
        domain_id="syn_design",
        release_ontology=release,
        design_ontology=design,
    )
    assert {s.id for s in bundle.sources} == {"E01", "V03S01", "V04S01"}
    assert bundle.entity_types[0].module == "表征样品"
    assert bundle.entity_types[0].evidence[0].source_id == "E01"
    assert bundle.entity_types[0].evidence[0].doi == "10.0000/hbk.1"
    assert bundle.parameter_catalog[0].module == "参数目录"
    assert bundle.parameter_catalog[0].evidence[0].location == "Clause 7.2"
    assert "[Q01] Units required:" in bundle.domain_rules
    assert "[V04Q01] Flexure specimen geometry" in bundle.domain_rules


def test_atlas_payload_and_canonical_sha256(ceramics_bundle: OntologyBundle) -> None:
    payload = bundle_to_atlas_html_payload(ceramics_bundle)
    assert payload["counts"] == {"entity": 6, "relation": 2, "attribute": 2, "parameter": 2}
    assert len(payload["rows"]) == 12
    assert compute_canonical_sha256({"b": 2, "a": 1}) == compute_canonical_sha256({"a": 1, "b": 2})


# ---------------------------------------------------------------------------
# 2. StructuralGate Positive & Negative Cases (R1 - R6)
# ---------------------------------------------------------------------------


def test_structural_gate_valid_bundle_passes(ceramics_bundle: OntologyBundle) -> None:
    patch = OntologyPatch(domain_id="ceramics_demo", baseline_version="1.0.0")
    report = evaluate_structural_gate(ceramics_bundle, patch, ceramics_bundle)
    assert report.passed is True
    assert report.error_count == 0


def test_gate_r1_duplicate_code_and_immutable_history(ceramics_bundle: OntologyBundle) -> None:
    bad = ceramics_bundle.model_copy(deep=True)
    # Duplicate code across entity and relation
    bad.relation_types[0].code = "GreenCompact"
    patch = OntologyPatch(domain_id="ceramics_demo", baseline_version="1.0.0")
    report = evaluate_structural_gate(None, patch, bad)
    assert report.passed is False
    assert any(e.rule_id == "G03" and e.code == "GreenCompact" for e in report.errors)

    # Changing IRI or kind against historical_codes
    bad2 = ceramics_bundle.model_copy(deep=True)
    bad2.entity_types[0].iri = "urn:ceramics:demo:MODIFIED"
    hist = {"CeramicMaterial": ("entity", "urn:ceramics:demo:CeramicMaterial")}
    report2 = evaluate_structural_gate(ceramics_bundle, patch, bad2, historical_codes=hist)
    assert report2.passed is False
    assert any(e.rule_id == "G03" and e.code == "CeramicMaterial" for e in report2.errors)

    # Duplicate IRI across two distinct codes -> error
    bad_dup_iri = ceramics_bundle.model_copy(deep=True)
    bad_dup_iri.entity_types[1].iri = bad_dup_iri.entity_types[0].iri
    report_dup_iri = evaluate_structural_gate(None, patch, bad_dup_iri)
    assert report_dup_iri.passed is False
    assert any(
        e.rule_id == "G03" and "IRI" in e.message
        for e in report_dup_iri.errors
    )

    # Cross-code historical IRI reuse -> error
    bad_hist_iri = ceramics_bundle.model_copy(deep=True)
    bad_hist_iri.entity_types.append(
        bad_hist_iri.entity_types[0].model_copy(
            update={"code": "BrandNewAlias", "iri": "urn:ceramics:demo:ArchivedCode"}
        )
    )
    hist_cross = {"ArchivedCode": ("entity", "urn:ceramics:demo:ArchivedCode")}
    report_hist_iri = evaluate_structural_gate(None, patch, bad_hist_iri, historical_codes=hist_cross)
    assert report_hist_iri.passed is False
    assert any(
        e.rule_id == "G03" and e.code == "BrandNewAlias"
        for e in report_hist_iri.errors
    )

    # Reusing a deleted historical code -> error
    bad_deleted_code = ceramics_bundle.model_copy(deep=True)
    bad_deleted_code.entity_types.append(
        bad_deleted_code.entity_types[0].model_copy(
            update={"code": "DeletedOldCode", "iri": "urn:ceramics:demo:DeletedOldCode"}
        )
    )
    bad_deleted_code.entity_types = [
        e for e in bad_deleted_code.entity_types if e.code != "CeramicMaterial"
    ]
    hist_deleted = {"DeletedOldCode": ("entity", "urn:ceramics:demo:DeletedOldCode")}
    report_deleted_code = evaluate_structural_gate(
        ceramics_bundle, patch, bad_deleted_code, historical_codes=hist_deleted
    )
    assert report_deleted_code.passed is False
    assert any(
        e.rule_id == "G03" and e.code == "DeletedOldCode"
        for e in report_deleted_code.errors
    )


def test_gate_r2_broken_references(ceramics_bundle: OntologyBundle) -> None:
    bad = ceramics_bundle.model_copy(deep=True)
    bad.entity_types[1].parent = "NonExistentParent"
    bad.relation_types[0].target = ["GhostEntity"]
    bad.properties[0].owners = ["GhostOwner"]
    bad.entity_types[2].lifecycle_status = "deprecated"
    bad.entity_types[2].replaced_by = "NonExistentReplacement"
    bad.entity_types[0].evidence.append(EvidenceAnchor(source_id="UNKNOWN_SRC", quote="bad ref"))

    patch = OntologyPatch(
        domain_id="ceramics_demo",
        baseline_version="1.0.0",
        entries=[PatchEntry(kind="entity", op="modify", code="CeramicMaterial")],
    )
    report = evaluate_structural_gate(ceramics_bundle, patch, bad)
    assert report.passed is False
    r2_errors = [e for e in report.errors if e.rule_id == "G04"]
    assert len(r2_errors) >= 5


def test_gate_r3_inheritance_cycle(ceramics_bundle: OntologyBundle) -> None:
    bad = ceramics_bundle.model_copy(deep=True)
    # Multi-node cycle: CeramicMaterial -> GreenCompact -> CeramicMaterial
    bad.entity_types[0].parent = "GreenCompact"
    patch = OntologyPatch(domain_id="ceramics_demo", baseline_version="1.0.0")
    report = evaluate_structural_gate(ceramics_bundle, patch, bad)
    assert report.passed is False
    cycles = [e for e in report.errors if e.rule_id == "G05"]
    assert len(cycles) == 1
    assert "cycle" in cycles[0].details

    # Self-loop
    bad_self = ceramics_bundle.model_copy(deep=True)
    bad_self.entity_types[0].parent = "CeramicMaterial"
    report_self = evaluate_structural_gate(ceramics_bundle, patch, bad_self)
    assert report_self.passed is False
    assert any(e.rule_id == "G05" for e in report_self.errors)


def test_gate_r4_endpoint_and_value_constraints(ceramics_bundle: OntologyBundle) -> None:
    # Empty relation source (G06), empty property datatype (G07), empty parameter units (G07)
    bad = ceramics_bundle.model_copy(deep=True)
    bad.relation_types[0].source = []
    bad.properties[0].datatype = ""
    bad.parameter_catalog[0].units = []
    patch = OntologyPatch(domain_id="ceramics_demo", baseline_version="1.0.0")
    report = evaluate_structural_gate(ceramics_bundle, patch, bad)
    assert report.passed is False
    r4_errors = [e for e in report.errors if e.rule_id in ("G06", "G07")]
    assert len(r4_errors) == 3

    # Wildcard (>=2 entities, 100% coverage -> error even on small ontologies; >80% on >=10 -> warning)
    small_wide = ceramics_bundle.model_copy(deep=True)
    assert len(small_wide.entity_types) == 6
    small_wide.relation_types[0].source = [e.code for e in small_wide.entity_types]  # 100% on 6 entities -> error
    report_small_wide = evaluate_structural_gate(None, patch, small_wide)
    assert report_small_wide.passed is False
    assert any(
        e.rule_id == "G06" and "100%" in e.message
        for e in report_small_wide.errors
    )

    wide = ceramics_bundle.model_copy(deep=True)
    for i in range(4):
        wide.entity_types.append(
            wide.entity_types[0].model_copy(
                update={"code": f"ExtraEntity{i}", "iri": f"urn:ceramics:demo:ExtraEntity{i}"}
            )
        )
    all_codes = [e.code for e in wide.entity_types]
    assert len(all_codes) == 10
    wide.relation_types[0].source = all_codes  # 100% -> error
    wide.relation_types[1].target = all_codes[:9]  # 90% -> warning
    report_wide = evaluate_structural_gate(None, patch, wide)
    assert report_wide.passed is False
    assert any(e.rule_id == "G06" for e in report_wide.errors)
    assert any(w.rule_id == "G06" for w in report_wide.warnings)


def test_gate_r5_evidence_completeness(ceramics_bundle: OntologyBundle) -> None:
    draft = TopicDraftBundle(
        draft_id="draft-r5",
        domain_id="ceramics_demo",
        title="R5 check",
        baseline_version="1.0.0",
        upserts={
            "entity_types": [
                {
                    "code": "FormalNoEv",
                    "name": "无证正式词",
                    "definition": "缺少证据的正式词条",
                    "parent": "CeramicMaterial",
                    "iri": "urn:ceramics:demo:FormalNoEv",
                    "source_note": "",
                    "adoption_status": "正式采用",
                    "evidence": [],
                },
                {
                    "code": "ConfirmedUnverifiedNoEv",
                    "name": "未独立核验正式词",
                    "definition": "使用真实发布状态串但无证据的词条也必须按 formal 阻断。",
                    "parent": "CeramicMaterial",
                    "iri": "urn:ceramics:demo:ConfirmedUnverifiedNoEv",
                    "source_note": "",
                    "adoption_status": "用户已确认并发布；来源声明未独立核验",
                    "evidence": [],
                },
                {
                    "code": "CandidateNoEv",
                    "name": "无证候选词",
                    "definition": "允许仅作警告的候选词条",
                    "parent": "CeramicMaterial",
                    "iri": "urn:ceramics:demo:CandidateNoEv",
                    "source_note": "",
                    "adoption_status": "设计候选",
                    "evidence": [],
                },
            ]
        },
    )
    # 1) Refusing auto-downgrade -> G08 error blocks release
    patch, merged = compute_patch(ceramics_bundle, draft)
    report = evaluate_structural_gate(
        ceramics_bundle, patch, merged, allow_auto_downgrade=False
    )
    assert report.passed is False
    assert any(e.rule_id == "G08" and e.code == "FormalNoEv" for e in report.errors)
    assert any(
        e.rule_id == "G08" and e.code == "ConfirmedUnverifiedNoEv"
        for e in report.errors
    )
    assert any(w.rule_id == "G08" and w.code == "CandidateNoEv" for w in report.warnings)

    # 2) Default auto-downgrade -> G08 downgrades formal terms without anchors to candidate + warning
    patch2, merged2 = compute_patch(ceramics_bundle, draft)
    report2 = evaluate_structural_gate(ceramics_bundle, patch2, merged2)
    assert report2.passed is True
    assert set(report2.downgraded_codes) == {"FormalNoEv", "ConfirmedUnverifiedNoEv"}
    assert any(w.rule_id == "G08" and w.code == "FormalNoEv" for w in report2.warnings)


def test_gate_r6_soft_deprecation_isolation(ceramics_bundle: OntologyBundle) -> None:
    # 1) Physical deletion of baseline code -> error
    del_draft = TopicDraftBundle(
        draft_id="draft-del",
        domain_id="ceramics_demo",
        title="Illegal physical delete",
        baseline_version="1.0.0",
        explicit_deletes=["MeasurementRecord"],
    )
    del_patch, del_merged = compute_patch(ceramics_bundle, del_draft)
    del_report = evaluate_structural_gate(ceramics_bundle, del_patch, del_merged)
    assert del_report.passed is False
    assert any(
        e.rule_id == "G10" and e.code == "MeasurementRecord"
        for e in del_report.errors
    )

    # 2) Deprecating a code still referenced by active relation/entity/property -> error
    dep_draft = TopicDraftBundle(
        draft_id="draft-dep",
        domain_id="ceramics_demo",
        title="Deprecate referenced entity",
        baseline_version="1.0.0",
        deprecate=[{"code": "GreenCompact", "replaced_by": "CeramicMaterial"}],
    )
    dep_patch, dep_merged = compute_patch(ceramics_bundle, dep_draft)
    dep_report = evaluate_structural_gate(ceramics_bundle, dep_patch, dep_merged)
    assert dep_report.passed is False
    assert any(
        e.rule_id == "G10" and e.code == "transformsInto"
        for e in dep_report.errors
    )


# ---------------------------------------------------------------------------
# 3. Diff Engine & Rebase Tests
# ---------------------------------------------------------------------------


def test_subgraph_upsert_preserves_untouched_items(ceramics_bundle: OntologyBundle) -> None:
    draft = TopicDraftBundle(
        draft_id="draft-upsert-1",
        domain_id="ceramics_demo",
        title="Add BinderBurnout entity",
        baseline_version=ceramics_bundle.version,
        import_mode="subgraph_upsert",
        sources=[SourceRecord(id="SRC3", name="Binder Burnout Paper", doi="10.0000/burnout")],
        upserts={
            "entity_types": [
                {
                    "code": "BinderBurnoutProcess",
                    "name": "排胶工序",
                    "definition": "烧结前去除有机粘结剂的低温热处理过程。",
                    "parent": "SinteringProcess",
                    "iri": "urn:ceramics:demo:BinderBurnoutProcess",
                    "source_note": "SRC3 §2",
                    "adoption_status": "正式采用",
                    "module": "烧结与组织",
                    "why_needed": "区分低温粘结剂排胶与高温致密化烧结步骤。",
                    "evidence": [{"source_id": "SRC3", "location": "§2", "quote": "Debinding at 450 C."}],
                }
            ]
        },
    )
    patch, merged = compute_patch(ceramics_bundle, draft)
    assert len(merged.entity_types) == 7
    assert len(merged.relation_types) == 2
    assert len(merged.properties) == 2
    assert len(merged.parameter_catalog) == 2
    assert [e.op for e in patch.entries] == ["add"]
    assert merged.sha256 != ceramics_bundle.sha256

    report = evaluate_structural_gate(ceramics_bundle, patch, merged)
    assert report.passed is True


def test_full_snapshot_marks_missing_active_items_pending_deprecation(
    ceramics_bundle: OntologyBundle,
) -> None:
    # Provide only CeramicMaterial & GreenCompact in full_snapshot
    draft = TopicDraftBundle(
        draft_id="draft-full-1",
        domain_id="ceramics_demo",
        title="Full snapshot subset",
        baseline_version=ceramics_bundle.version,
        import_mode="full_snapshot",
        upserts={
            "entity_types": [
                ceramics_bundle.entity_types[0].model_dump(),
                ceramics_bundle.entity_types[1].model_dump(),
            ]
        },
    )
    patch, merged = compute_patch(ceramics_bundle, draft)
    # 12 baseline items - 2 upserted = 10 pending deprecations; R6 blocks while unresolved
    assert len(patch.pending_deprecations) == 10
    assert len(patch.unmatched_baseline_codes) == 10
    assert "SinteredBody" in patch.pending_deprecations
    sintered = next(e for e in merged.entity_types if e.code == "SinteredBody")
    assert sintered.lifecycle_status == "deprecated"

    unresolved_report = evaluate_structural_gate(ceramics_bundle, patch, merged)
    assert unresolved_report.passed is False
    assert any(
        e.rule_id == "G10" and ("pending_deprecations" in e.message or e.code in patch.pending_deprecations)
        for e in unresolved_report.errors
    )

    # Resolve pending_deprecations via explicit per-item deprecation_decisions:
    # retain referenced items, deprecate isolated leaf parameter RelativeDensity -> clears pending_deprecations & passes Gate
    retain_codes = [c for c in patch.unmatched_baseline_codes if c != "RelativeDensity"]
    decisions = {c: "retain" for c in retain_codes}
    decisions["RelativeDensity"] = "deprecate"
    resolved_draft = draft.model_copy(update={"deprecation_decisions": decisions})
    resolved_patch, resolved_merged = compute_patch(ceramics_bundle, resolved_draft)
    assert resolved_patch.pending_deprecations == []
    assert resolved_patch.unmatched_baseline_codes == patch.unmatched_baseline_codes
    resolved_param = next(p for p in resolved_merged.parameter_catalog if p.code == "RelativeDensity")
    assert resolved_param.lifecycle_status == "deprecated"
    retained_sintered = next(e for e in resolved_merged.entity_types if e.code == "SinteredBody")
    assert retained_sintered.lifecycle_status == "active"
    resolved_report = evaluate_structural_gate(ceramics_bundle, resolved_patch, resolved_merged)
    assert resolved_report.passed is True


def test_rebase_success_and_field_level_conflict(ceramics_bundle: OntologyBundle) -> None:
    # Advance HEAD with a non-overlapping addition
    head_draft = TopicDraftBundle(
        draft_id="head-advance",
        domain_id="ceramics_demo",
        title="Add PorePhase on HEAD",
        baseline_version="1.0.0",
        upserts={
            "entity_types": [
                {
                    "code": "PorePhase",
                    "name": "气孔相",
                    "definition": "烧结残留闭气孔。",
                    "parent": "CeramicMaterial",
                    "iri": "urn:ceramics:demo:PorePhase",
                    "source_note": "SRC1 §3.5",
                    "adoption_status": "正式采用",
                }
            ]
        },
    )
    _p1, new_head = compute_patch(ceramics_bundle, head_draft)
    new_head.version = "1.1.0"

    # Non-conflicting draft modifying SinteringPeakTemp definition
    clean_draft = TopicDraftBundle(
        draft_id="draft-clean",
        domain_id="ceramics_demo",
        title="Refine SinteringPeakTemp definition",
        baseline_version="1.0.0",
        baseline_sha256=ceramics_bundle.sha256,
        upserts={
            "parameter_catalog": [
                {
                    "code": "SinteringPeakTemp",
                    "definition": "烧结最高保温温度设定值（含热电偶校正）。",
                }
            ]
        },
    )
    res_ok = rebase_draft(ceramics_bundle, new_head, clean_draft)
    assert res_ok.success is True
    assert res_ok.conflicts == []
    assert res_ok.updated_draft is not None
    assert res_ok.updated_draft.baseline_version == "1.1.0"
    assert res_ok.updated_draft.baseline_sha256 == new_head.sha256
    assert res_ok.gate_report is not None and res_ok.gate_report.passed is True
    assert res_ok.merged_bundle is not None
    assert any(e.code == "PorePhase" for e in res_ok.merged_bundle.entity_types)

    # Conflicting draft: both HEAD and draft modify CeramicMaterial.definition differently
    new_head_conflict = new_head.model_copy(deep=True)
    new_head_conflict.entity_types[0].definition = "HEAD修改后的陶瓷材料定义。"

    conflicting_draft = TopicDraftBundle(
        draft_id="draft-conflict",
        domain_id="ceramics_demo",
        title="Conflicting CeramicMaterial definition",
        baseline_version="1.0.0",
        upserts={
            "entity_types": [
                {
                    "code": "CeramicMaterial",
                    "definition": "草稿修改后的陶瓷材料定义。",
                }
            ]
        },
    )
    res_err = rebase_draft(ceramics_bundle, new_head_conflict, conflicting_draft)
    assert res_err.success is False
    assert len(res_err.conflicts) == 1
    assert res_err.conflicts[0].code == "CeramicMaterial"
    assert res_err.conflicts[0].field == "definition"


# ---------------------------------------------------------------------------
# 4. Offline HTML Compiler Tests
# ---------------------------------------------------------------------------


def test_compile_offline_atlas_html_zero_external_links(ceramics_bundle: OntologyBundle) -> None:
    echarts_path = (
        Path(__file__).resolve().parents[2]
        / "frontend"
        / "node_modules"
        / "echarts"
        / "dist"
        / "echarts.min.js"
    )
    html_out = compile_offline_atlas_html(
        ceramics_bundle,
        echarts_js_path=echarts_path if echarts_path.is_file() else None,
    )

    # Zero external script/link/@import URLs
    assert not re.search(r"<script[^>]+src\s*=", html_out, re.IGNORECASE)
    assert not re.search(r"<link[^>]+href\s*=\s*['\"]https?://", html_out, re.IGNORECASE)
    assert "@import url(" not in html_out.lower()

    # Aesthetic tokens & metadata (UI-SPEC v1 neutral light canvas + ink blue accent)
    assert "#f7f7f5" in html_out
    assert "#2f5d8a" in html_out
    assert "#1f2328" in html_out
    assert "#fff5df" not in html_out
    assert "#f4f1ea" not in html_out
    assert ceramics_bundle.version in html_out
    assert ceramics_bundle.sha256 in html_out
    if echarts_path.is_file():
        assert "echarts" in html_out.lower()

    # Round-trip embedded #ontology-data JSON
    parsed = extract_html_ontology_data(html_out)
    assert parsed["version"] == ceramics_bundle.version
    assert parsed["counts"]["entity"] == 6
    assert any(r["code"] == "SinteringPeakTemp" for r in parsed["rows"])

    # Also verify safe script-tag escaping when definition contains </script>
    xss_bundle = ceramics_bundle.model_copy(deep=True)
    xss_bundle.entity_types[0].definition = "Test </script><script>alert(1)</script>"
    html_escaped = compile_offline_atlas_html(xss_bundle, echarts_js_path=None)
    parsed_escaped = extract_html_ontology_data(html_escaped)
    assert parsed_escaped["rows"][0]["project_definition"] == "Test </script><script>alert(1)</script>"
