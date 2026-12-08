"""Idempotent bootstrap from read-only materials into the ontology data Git repository."""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path
from typing import Any

from workbench.actor import ActorContext
from workbench.governance.git_repo import (
    commit_all_if_dirty,
    create_release_tag,
    ensure_data_git_repo,
    tag_exists,
)
from workbench.governance.release_service import submit_or_update_draft
from workbench.governance.store import (
    domain_dir,
    init_sqlite_db,
    rebuild_fts_index,
    release_dir,
    sync_registry_for_domain,
    utc_now_iso,
    write_maturity,
    write_release_snapshot,
    write_stage_mapping,
)
from workbench.meta_schema.converter import (
    compute_canonical_sha256,
    export_kg_ontology_1,
    extract_html_ontology_data,
    synthesize_bundle_from_sources,
)
from workbench.meta_schema.html_compiler import compile_offline_atlas_html
from workbench.meta_schema.models import (
    MaturityCell,
    OntologyBundle,
    ProcessStageId,
    StageMappingSpec,
    StageRule,
)
from workbench.plugin_host.static_fallback import build_lfp_v01_demo_draft


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _copy_if_changed(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists() and _sha256_file(src) == _sha256_file(dst):
        return
    shutil.copyfile(src, dst)


def _build_stage_mapping(domain_id: str) -> StageMappingSpec:
    if domain_id == "steel":
        return StageMappingSpec(
            domain_id="steel",
            shared_foundation_modules=[
                "材料与追溯",
                "组织与空间",
                "来源与知识",
                "规范来源",
            ],
            shared_foundation_codes=[
                "MaterialBatch",
                "Workpiece",
                "MaterialStateSnapshot",
                "Document",
                "ScientificClaim",
                "ProcessType",
                "ProcessRoute",
                "ProcessEvent",
            ],
            rules=[
                StageRule(
                    stage="recipe",
                    modules=["实验与计算", "工艺物料", "牌号订货"],
                    ancestor_codes=[
                        "RawMaterialBatch",
                        "CompositionRecord",
                        "CompositionEntry",
                        "ChemicalComponent",
                        "GradeSpecification",
                    ],
                    name_keywords=["原料", "成分", "配料", "牌号", "化学组分", "实验", "配方"],
                ),
                StageRule(
                    stage="process",
                    modules=[
                        "工艺执行",
                        "工艺与条件",
                        "工艺扩展",
                        "工艺设备",
                        "连接表面",
                        "炉批追溯",
                    ],
                    ancestor_codes=[
                        "ProcessExecution",
                        "ProcessStageExecution",
                        "Equipment",
                        "ProcessSpecification",
                    ],
                    name_keywords=[
                        "炼铁",
                        "炼钢",
                        "连铸",
                        "轧制",
                        "精炼",
                        "拉拔",
                        "热处理",
                        "焊接",
                        "表面",
                        "焦化",
                        "工艺",
                        "设备",
                    ],
                ),
                StageRule(
                    stage="characterize",
                    modules=["参数计量", "量值与测量", "指标边界", "国内手册"],
                    ancestor_codes=[
                        "CharacterisationExecution",
                        "Sample",
                        "DefectInspectionExecution",
                    ],
                    name_keywords=["表征", "测量", "指标", "试样", "检测", "测试", "金相", "力学"],
                ),
                StageRule(
                    stage="quality",
                    modules=["质量", "质量与评级", "质量处置", "检验验收", "材料产品"],
                    ancestor_codes=[
                        "QualityAssessment",
                        "InspectionDocument",
                        "RetestExecution",
                        "RepairExecution",
                        "OrderAgreement",
                    ],
                    name_keywords=[
                        "质量",
                        "检验",
                        "验收",
                        "评级",
                        "缺陷",
                        "复验",
                        "修补",
                        "处置",
                        "判定",
                        "规范",
                    ],
                ),
            ],
        )

    return StageMappingSpec(
        domain_id=domain_id,
        shared_foundation_modules=["对象", "活动", "条件", "关系", "属性"],
        shared_foundation_codes=["E167b10abc6", "Eb2548636f0", "E72f1cf759c"],
        rules=[
            StageRule(
                stage="recipe",
                modules=["材料"],
                ancestor_codes=["Ece60171d74"],
                name_keywords=[
                    "原料",
                    "配方",
                    "配料",
                    "投料",
                    "锂源",
                    "铁源",
                    "磷源",
                    "碳源",
                    "前驱体",
                    "浆料",
                    "化学",
                    "组分",
                    "材料",
                ],
            ),
            StageRule(
                stage="process",
                modules=["工序", "设备"],
                ancestor_codes=[
                    "E2e42e7b835",
                    "E3792dae1dc",
                    "E01f2c16cda",
                    "Ebf25a9099a",
                    "Ec1f05b9d30",
                ],
                name_keywords=[
                    "工序",
                    "工艺步骤",
                    "工艺执行",
                    "设备",
                    "工装",
                    "混合",
                    "研磨",
                    "砂磨",
                    "球磨",
                    "喷雾干燥",
                    "预烧",
                    "碳包覆",
                    "高温烧结",
                    "粉碎",
                    "分级",
                    "熔炼",
                    "铸造",
                    "轧制",
                    "挤压",
                    "热处理",
                    "时效",
                    "焊接",
                ],
            ),
            StageRule(
                stage="characterize",
                modules=["检测", "指标"],
                ancestor_codes=[
                    "E43b6c32fad",
                    "Ee03bddb3de",
                    "E94678a47af",
                    "E1554a82299",
                    "Ef9f375e2b0",
                ],
                name_keywords=[
                    "检测",
                    "指标",
                    "检测活动",
                    "检测设备",
                    "检测结果",
                    "取样活动",
                    "样品",
                    "拉曼",
                    "粒度",
                    "比表面积",
                    "容量",
                    "密度",
                    "力学",
                ],
            ),
            StageRule(
                stage="quality",
                ancestor_codes=[
                    "E97eb60cf5d",
                    "E235ab00b79",
                    "E5733bbad0d",
                    "E8a68c77bb9",
                    "E8cf0cb6446",
                    "E49deaf7da2",
                ],
                name_keywords=[
                    "质量要求",
                    "合格判定",
                    "不合格判定",
                    "偏差处置",
                    "放行活动",
                    "规范文件",
                    "标准",
                    "检验",
                    "验收",
                    "放行",
                ],
            ),
        ],
    )


def _assert_kg_roundtrip_equal(
    domain_id: str,
    bundle: OntologyBundle,
    original_release_json: dict[str, Any],
    expected_total: int,
) -> None:
    actual_total = (
        len(bundle.entity_types)
        + len(bundle.relation_types)
        + len(bundle.properties)
        + len(bundle.parameter_catalog)
    )
    if actual_total != expected_total:
        raise AssertionError(
            f"{domain_id}: expected {expected_total} total terms, got {actual_total}"
        )

    projected = export_kg_ontology_1(bundle, include_deprecated=True)
    if projected["version"] != original_release_json["version"]:
        raise AssertionError(
            f"{domain_id}: version mismatch {projected['version']} != {original_release_json['version']}"
        )
    if projected["sha256"] != original_release_json["sha256"]:
        raise AssertionError(
            f"{domain_id}: sha256 mismatch {projected['sha256']} != {original_release_json['sha256']}"
        )

    key_fields_by_section: dict[str, tuple[str, ...]] = {
        "entity_types": ("code", "name", "parent"),
        "relation_types": ("code", "name", "source", "target"),
        "properties": ("code", "name", "owners", "datatype"),
        "parameter_catalog": ("code", "name", "units"),
    }
    for section, fields in key_fields_by_section.items():
        orig_rows = {item["code"]: item for item in original_release_json.get(section, [])}
        proj_rows = {item["code"]: item for item in projected.get(section, [])}
        if set(orig_rows.keys()) != set(proj_rows.keys()):
            raise AssertionError(f"{domain_id}.{section}: code set mismatch")
        for code, orig_item in orig_rows.items():
            proj_item = proj_rows[code]
            for fld in fields:
                if orig_item.get(fld) != proj_item.get(fld):
                    raise AssertionError(
                        f"{domain_id}.{section}[{code}].{fld}: {proj_item.get(fld)!r} != {orig_item.get(fld)!r}"
                    )


def _read_optional_text(path: Path) -> str:
    if path.exists():
        return path.read_text(encoding="utf-8")
    return ""


def bootstrap_data_repo(
    materials_dir: Path,
    data_dir: Path,
    actor: ActorContext,
    echarts_bundle_path: Path | None = None,
) -> dict[str, Any]:
    """Idempotently synthesize and initialize the ontology-workbench-data Git repository."""
    if not materials_dir.exists():
        raise FileNotFoundError(f"Materials directory not found: {materials_dir}")

    ensure_data_git_repo(data_dir, actor)
    init_sqlite_db(data_dir)

    yongxin_dir = materials_dir / "yongxin-03"
    seed_path = materials_dir / "specs" / "map-seed.json"
    seed_data = json.loads(seed_path.read_text(encoding="utf-8")) if seed_path.exists() else {}
    seed_cells = seed_data.get("cells", {})
    empty_demo_note = str(
        seed_data.get("empty_demo_note") or "alu.quality=0 仅演示空态，非最终成熟度判定"
    )

    domain_specs = [
        {
            "domain_id": "steel",
            "display_name": "钢铁",
            "expected_total": 425,
            "folder": yongxin_dir / "钢铁工艺本体",
            "release_json": yongxin_dir / "钢铁工艺本体" / "工作台发布版" / "ontology.json",
            "html_path": yongxin_dir / "钢铁工艺本体" / "钢铁本体结构关系图.html",
            "export_json": None,
            "design_json": yongxin_dir / "钢铁工艺本体" / "设计定义" / "ontology_v0.4.json",
            "rules_paths": [
                yongxin_dir / "钢铁工艺本体" / "工作台发布版" / "抽取规则.txt",
            ],
            "audit_dir": None,
            "samples_json": None,
        },
        {
            "domain_id": "alu",
            "display_name": "铝合金",
            "expected_total": 266,
            "folder": yongxin_dir / "铝合金工艺本体",
            "release_json": yongxin_dir / "铝合金工艺本体" / "工作台发布版" / "ontology.json",
            "html_path": yongxin_dir / "铝合金工艺本体" / "导出包" / "本体展示.html",
            "export_json": yongxin_dir / "铝合金工艺本体" / "导出包" / "ontology.json",
            "design_json": None,
            "rules_paths": [
                yongxin_dir / "铝合金工艺本体" / "导出包" / "domain-rules.txt",
                yongxin_dir / "铝合金工艺本体" / "工作台发布版" / "抽取规则.txt",
            ],
            "audit_dir": yongxin_dir / "铝合金工艺本体" / "版本审计",
            "samples_json": yongxin_dir / "铝合金工艺本体" / "正文到图谱真实样例.json",
        },
        {
            "domain_id": "lfp",
            "display_name": "磷酸铁锂（LFP）",
            "expected_total": 274,
            "folder": yongxin_dir / "磷酸铁锂工艺本体",
            "release_json": yongxin_dir / "磷酸铁锂工艺本体" / "工作台发布版" / "ontology.json",
            "html_path": yongxin_dir / "磷酸铁锂工艺本体" / "导出包" / "本体展示.html",
            "export_json": yongxin_dir / "磷酸铁锂工艺本体" / "导出包" / "ontology.json",
            "design_json": None,
            "rules_paths": [
                yongxin_dir / "磷酸铁锂工艺本体" / "导出包" / "domain-rules.txt",
                yongxin_dir / "磷酸铁锂工艺本体" / "工作台发布版" / "抽取规则.txt",
            ],
            "audit_dir": yongxin_dir / "磷酸铁锂工艺本体" / "版本审计",
            "samples_json": yongxin_dir / "磷酸铁锂工艺本体" / "正文到图谱真实样例.json",
        },
    ]

    summary_domains: list[dict[str, Any]] = []
    lfp_bundle: OntologyBundle | None = None

    for cfg in domain_specs:
        did = str(cfg["domain_id"])
        ddir = domain_dir(data_dir, did)
        ddir.mkdir(parents=True, exist_ok=True)

        release_json = json.loads(cfg["release_json"].read_text(encoding="utf-8"))
        html_src: Path = cfg["html_path"]
        html_text = html_src.read_text(encoding="utf-8")
        html_data = extract_html_ontology_data(html_text)

        export_json = (
            json.loads(cfg["export_json"].read_text(encoding="utf-8"))
            if cfg["export_json"] and cfg["export_json"].exists()
            else None
        )
        design_json = (
            json.loads(cfg["design_json"].read_text(encoding="utf-8"))
            if cfg["design_json"] and cfg["design_json"].exists()
            else None
        )

        domain_rules = ""
        for rpath in cfg["rules_paths"]:
            text = _read_optional_text(rpath)
            if text.strip():
                domain_rules = text
                break

        bundle = synthesize_bundle_from_sources(
            domain_id=did,
            release_ontology=release_json,
            html_data=html_data,
            export_ontology=export_json,
            design_ontology=design_json,
            domain_rules=domain_rules,
        )
        _assert_kg_roundtrip_equal(
            did, bundle, release_json, int(cfg["expected_total"])
        )
        if did == "lfp":
            lfp_bundle = bundle

        # Copy byte-for-byte original HTML and release ontology.json into exhibits-original/
        exhibits_dir = ddir / "exhibits-original"
        exhibits_dir.mkdir(parents=True, exist_ok=True)
        copied_html = exhibits_dir / html_src.name
        _copy_if_changed(html_src, copied_html)
        if _sha256_file(html_src) != _sha256_file(copied_html):
            raise AssertionError(f"{did}: original HTML SHA-256 mismatch after copy")
        _copy_if_changed(cfg["release_json"], exhibits_dir / "ontology.json")

        # Copy history-audits/*.json
        audits_dst = ddir / "history-audits"
        audits_dst.mkdir(parents=True, exist_ok=True)
        if cfg["audit_dir"] and cfg["audit_dir"].exists():
            for jf in sorted(cfg["audit_dir"].glob("*.json")):
                _copy_if_changed(jf, audits_dst / jf.name)
        if cfg["samples_json"] and cfg["samples_json"].exists():
            _copy_if_changed(
                cfg["samples_json"], audits_dst / cfg["samples_json"].name
            )

        # Write release snapshot if not yet present (idempotent)
        rdir = release_dir(data_dir, did, bundle.version)
        if not (rdir / "bundle.json").exists():
            kg_proj = export_kg_ontology_1(bundle)
            atlas_html = compile_offline_atlas_html(
                bundle, echarts_js_path=echarts_bundle_path
            )
            manifest = {
                "domain_id": did,
                "version": bundle.version,
                "parent_version": None,
                "package_sha256": bundle.sha256,
                "file_sha256": compute_canonical_sha256(kg_proj),
                "draft_id": None,
                "released_by": actor.name,
                "released_by_email": actor.email,
                "released_at": utc_now_iso(),
                "source": "bootstrap-data",
                "original_html_sha256": _sha256_file(copied_html),
            }
            write_release_snapshot(
                data_dir=data_dir,
                domain_id=did,
                version=bundle.version,
                bundle=bundle,
                ontology_json_dict=kg_proj,
                domain_rules=bundle.domain_rules,
                atlas_html=atlas_html,
                manifest=manifest,
            )

        sync_registry_for_domain(
            data_dir=data_dir,
            domain_id=did,
            display_name=str(cfg["display_name"]),
            owner=actor.name,
            head_version=bundle.version,
        )

        if not (ddir / "stage-mapping.json").exists():
            write_stage_mapping(data_dir, did, _build_stage_mapping(did))

        if not (ddir / "maturity.json").exists():
            raw_cells = seed_cells.get(did, {})
            cells: dict[str, MaturityCell] = {}
            stages: tuple[ProcessStageId, ...] = (
                "recipe",
                "process",
                "characterize",
                "quality",
            )
            for st in stages:
                lvl = raw_cells.get(st)
                note = "初始化成熟度种子（来自 specs/map-seed.json）"
                if did == "alu" and st == "quality" and lvl == 0:
                    note = empty_demo_note
                cells[st] = MaturityCell(
                    domain_id=did,
                    stage=st,
                    level=lvl if lvl in (0, 1, 2, 3) else None,
                    source_kind="seed_demo",
                    note=note,
                    evidence_refs=["specs/map-seed.json"],
                    updated_by=actor.name,
                    updated_at=utc_now_iso(),
                )
            write_maturity(data_dir, did, cells)

        rebuild_fts_index(data_dir, did, bundle)
        summary_domains.append(
            {
                "domain_id": did,
                "version": bundle.version,
                "total_terms": cfg["expected_total"],
                "original_html_sha256": _sha256_file(copied_html),
            }
        )

    # Seed LFP V0.1 static fallback draft if not already created
    if lfp_bundle is not None:
        v01_dir = domain_dir(data_dir, "lfp") / "drafts" / "lfp-powder-process-v0.1"
        if not (v01_dir / "draft.json").exists():
            samples_path = yongxin_dir / "磷酸铁锂工艺本体" / "正文到图谱真实样例.json"
            v01_draft = build_lfp_v01_demo_draft(lfp_bundle, samples_path, actor)
            submit_or_update_draft(data_dir, "lfp", v01_draft, actor)

    commit_sha = commit_all_if_dirty(
        data_dir,
        "chore(bootstrap): initialize steel, alu, and lfp ontology releases",
        actor,
    )
    for dom in summary_domains:
        tag_name = f"{dom['domain_id']}/{dom['version']}"
        if not tag_exists(data_dir, tag_name):
            create_release_tag(
                data_dir,
                dom["domain_id"],
                dom["version"],
                actor,
                message=f"Bootstrap release {tag_name}",
                exist_ok=True,
            )

    return {
        "data_dir": str(data_dir),
        "commit_sha": commit_sha,
        "domains": summary_domains,
    }
