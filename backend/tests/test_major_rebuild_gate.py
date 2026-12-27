"""Offline tests for SemVer major_rebuild gate seam (G03/G10/G13 protection vs 2.0.0 semantic-code rebuild)."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from workbench.config import WorkbenchSettings
from workbench.extraction.tbox_fusion_guard import check_g13_tbox_fusion_stability
from workbench.governance.store import (
    read_release_bundle,
    sync_registry_for_domain,
    write_domain_meta,
    write_release_snapshot,
)
from workbench.main import create_app
from workbench.meta_schema.converter import compute_canonical_sha256, export_kg_ontology_1
from workbench.meta_schema.models import EntityType, EvidenceAnchor, OntologyBundle, SourceRecord


def _seed_legacy_import_domain(tmp_path: Path, version: str = "1.0.0+import.13") -> Path:
    """Seed a minimal lfp domain at a legacy version containing hash code E28ec1092f3."""
    data_dir = tmp_path / "major_rebuild_repo"
    data_dir.mkdir(parents=True, exist_ok=True)
    legacy_bundle = OntologyBundle(
        domain_id="lfp",
        domain_name="磷酸铁锂",
        version=version,
        sha256="",
        entity_types=[
            EntityType(
                code="E28ec1092f3",
                name="喷雾干燥",
                definition="旧版哈希编码的喷雾干燥工序节点。",
                module="制备与工艺",
                evidence=[
                    EvidenceAnchor(
                        source_id="S1",
                        location="Section 1",
                        quote="The slurry was spray dried to obtain the precursor.",
                        modeling_reason="Legacy hash entity",
                    )
                ],
            )
        ],
        sources=[SourceRecord(id="S1", name="LFP Handbook", kind="handbook")],
    )
    legacy_bundle = legacy_bundle.model_copy(
        update={
            "sha256": compute_canonical_sha256(
                legacy_bundle.model_dump(mode="json", exclude={"sha256"})
            )
        }
    )
    kg_proj = export_kg_ontology_1(legacy_bundle)
    write_domain_meta(
        data_dir,
        "lfp",
        {
            "id": "lfp",
            "display_name": "磷酸铁锂",
            "head_version": version,
            "owner": "admin",
        },
    )
    write_release_snapshot(
        data_dir=data_dir,
        domain_id="lfp",
        version=version,
        bundle=legacy_bundle,
        ontology_json_dict=kg_proj,
        domain_rules="磷酸铁锂领域抽取规则",
        atlas_html="<html>legacy</html>",
        manifest={
            "domain_id": "lfp",
            "version": version,
            "package_sha256": legacy_bundle.sha256,
        },
    )
    sync_registry_for_domain(
        data_dir=data_dir,
        domain_id="lfp",
        display_name="磷酸铁锂",
        owner="admin",
        head_version=version,
    )
    return data_dir


def test_major_rebuild_default_false_blocks_deletion_and_same_major_flag(tmp_path: Path) -> None:
    """Default major_rebuild=False strictly blocks code deletion (G10/G13); major_rebuild=True rejects same-major bumps (G03)."""
    data_dir = _seed_legacy_import_domain(tmp_path)
    client = TestClient(create_app(WorkbenchSettings(data_dir=data_dir)))

    r_imp = client.post(
        "/api/v1/domains/lfp/drafts/import-json",
        json={
            "draft_id": "draft-v2-rebuild",
            "title": "LFP 2.0.0 规范化语义编码重构",
            "import_mode": "full_snapshot",
            "payload": {
                "upserts": {
                    "entity_types": [
                        {
                            "code": "SprayDryingProcess",
                            "name": "喷雾干燥",
                            "definition": "规范化英文语义编码的喷雾干燥制备工序。",
                            "module": "制备与工艺",
                            "evidence": [
                                {
                                    "source_id": "S1",
                                    "location": "Section 1",
                                    "quote": "The slurry was spray dried to obtain the precursor.",
                                    "modeling_reason": "2.0.0 规范语义码替代旧哈希码",
                                }
                            ],
                        }
                    ]
                },
                "sources": [{"id": "S1", "name": "LFP Handbook", "kind": "handbook"}],
            },
        },
    )
    assert r_imp.status_code == 201, r_imp.text

    # 1. Default major_rebuild=False MUST block dropping legacy code E28ec1092f3 (G10)
    r_default = client.post(
        "/api/v1/domains/lfp/drafts/draft-v2-rebuild/approve-release",
        json={"new_version": "2.0.0", "review_comment": "default mode must block"},
    )
    assert r_default.status_code == 422, r_default.text
    assert any(
        e["rule_id"] == "G10" for e in r_default.json()["detail"]["gate_report"]["errors"]
    )

    # 2. major_rebuild=True WITHOUT major version increment (1.0.0+import.13 -> 1.0.0+import.14) MUST be blocked (G03)
    r_same_major = client.post(
        "/api/v1/domains/lfp/drafts/draft-v2-rebuild/approve-release",
        json={
            "new_version": "1.0.0+import.14",
            "review_comment": "same major version must block",
            "major_rebuild": True,
        },
    )
    assert r_same_major.status_code == 422, r_same_major.text
    assert any(
        e["rule_id"] == "G03" for e in r_same_major.json()["detail"]["gate_report"]["errors"]
    )

    # 3. G13 T-Box guard continues to block deletion when major_rebuild=False, and allows when major_rebuild=True
    base_bundle = read_release_bundle(data_dir, "lfp", "1.0.0+import.13")
    g13_block, _ = check_g13_tbox_fusion_stability(
        baseline_bundle=base_bundle, additions={}, explicit_deletes=["E28ec1092f3"]
    )
    assert g13_block
    g13_ok, _ = check_g13_tbox_fusion_stability(
        baseline_bundle=base_bundle,
        additions={},
        explicit_deletes=["E28ec1092f3"],
        major_rebuild=True,
    )
    assert g13_ok == []


def test_major_rebuild_true_releases_2_0_0_and_preserves_legacy_snapshot(tmp_path: Path) -> None:
    """major_rebuild=True with 1.0.0+import.13 -> 2.0.0 adopts clean semantic codes while keeping legacy release readable."""
    data_dir = _seed_legacy_import_domain(tmp_path)
    client = TestClient(create_app(WorkbenchSettings(data_dir=data_dir)))

    r_imp = client.post(
        "/api/v1/domains/lfp/drafts/import-json",
        json={
            "draft_id": "draft-v2-clean",
            "title": "LFP 2.0.0 规范化大版本重建",
            "import_mode": "full_snapshot",
            "payload": {
                "upserts": {
                    "entity_types": [
                        {
                            "code": "SprayDryingProcess",
                            "name": "喷雾干燥",
                            "definition": "采用规范英文语义编码重构后的喷雾干燥制备工序。",
                            "module": "制备与工艺",
                            "evidence": [
                                {
                                    "source_id": "S1",
                                    "location": "Section 1",
                                    "quote": "The slurry was spray dried to obtain the precursor.",
                                    "modeling_reason": "2.0.0 规范语义码",
                                }
                            ],
                        }
                    ]
                },
                "sources": [{"id": "S1", "name": "LFP Handbook", "kind": "handbook"}],
            },
        },
    )
    assert r_imp.status_code == 201, r_imp.text

    r_rel = client.post(
        "/api/v1/domains/lfp/drafts/draft-v2-clean/approve-release",
        json={
            "new_version": "2.0.0",
            "review_comment": "2.0.0 规范化大版本发布",
            "major_rebuild": True,
        },
    )
    assert r_rel.status_code == 200, r_rel.text
    rel_data = r_rel.json()
    assert rel_data["version"] == "2.0.0"
    assert rel_data["manifest"]["major_rebuild"] is True

    # New 2.0.0 HEAD bundle has ONLY the clean semantic code, zero legacy E... hash codes
    b_new = client.get("/api/v1/domains/lfp/bundle").json()["bundle"]
    assert b_new["version"] == "2.0.0"
    assert [e["code"] for e in b_new["entity_types"]] == ["SprayDryingProcess"]

    # Legacy 1.0.0+import.13 snapshot directory remains intact and readable for rollback/audit
    legacy_file = data_dir / "domains" / "lfp" / "releases" / "1.0.0+import.13" / "bundle.json"
    assert legacy_file.is_file()
    b_old = client.get(
        "/api/v1/domains/lfp/bundle", params={"version": "1.0.0+import.13"}
    ).json()["bundle"]
    assert b_old["version"] == "1.0.0+import.13"
    assert [e["code"] for e in b_old["entity_types"]] == ["E28ec1092f3"]

    # Subsequent in-bundle structural check still enforces G05 cycle even with major_rebuild=True
    r_bad = client.post(
        "/api/v1/domains/lfp/drafts/import-json",
        json={
            "draft_id": "draft-v3-cycle",
            "title": "环路校验不应被 major_rebuild 绕过",
            "import_mode": "full_snapshot",
            "payload": {
                "upserts": {
                    "entity_types": [
                        {
                            "code": "CycleAlpha",
                            "name": "环路甲",
                            "parent": "CycleBeta",
                            "definition": "测试环路甲。",
                            "evidence": [
                                {
                                    "source_id": "S1",
                                    "location": "Section 1",
                                    "quote": "The slurry was spray dried to obtain the precursor.",
                                    "modeling_reason": "test",
                                }
                            ],
                        },
                        {
                            "code": "CycleBeta",
                            "name": "环路乙",
                            "parent": "CycleAlpha",
                            "definition": "测试环路乙。",
                            "evidence": [
                                {
                                    "source_id": "S1",
                                    "location": "Section 1",
                                    "quote": "The slurry was spray dried to obtain the precursor.",
                                    "modeling_reason": "test",
                                }
                            ],
                        },
                    ]
                },
                "sources": [{"id": "S1", "name": "LFP Handbook", "kind": "handbook"}],
            },
        },
    )
    assert r_bad.status_code == 201, r_bad.text
    r_bad_rel = client.post(
        "/api/v1/domains/lfp/drafts/draft-v3-cycle/approve-release",
        json={"new_version": "3.0.0", "review_comment": "cycle must still block", "major_rebuild": True},
    )
    assert r_bad_rel.status_code == 422, r_bad_rel.text
    assert any(
        e["rule_id"] == "G05" for e in r_bad_rel.json()["detail"]["gate_report"]["errors"]
    )
