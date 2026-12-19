"""Canonical Ontology Atlas V1.0 (M1–M8) definitions, deterministic classification, and panorama coverage.

Single authoritative source of truth shared across Panorama, Atlas, Builder, and QA:
- OnticDomain (C-PSPP): M1–M5
- EpistemicDomain:      M6–M8

Legacy bundles (`steel 0.4`, `alu 1.0.0+import.15`, `lfp 1.0.0+import.13`) are never
mutated on disk; their terms are projected deterministically onto M1–M8, keeping
`M5 服役表现` strictly at 0 (`is_unbuilt=True`) for those three legacy domains.
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import Any, Literal

from workbench.governance.store import list_domains, read_release_bundle
from workbench.meta_schema.atlas_v1_mappings import (
    EXPLICIT_CODE_MODULE as _EXPLICIT_CODE_MODULE,
    LEGACY_MODULE_MAP,
    MODULE_NAME_KEYWORDS,
    TERM_NAME_KEYWORDS as _TERM_NAME_KEYWORDS,
)
from workbench.meta_schema.models import OntologyBundle

AtlasModuleId = Literal["M1", "M2", "M3", "M4", "M5", "M6", "M7", "M8"]
AtlasDomainRow = Literal["ontic", "epistemic"]

SCHEMA_VERSION = "1.0"
ARCHITECTURE_NAME = "Ontology Atlas V1.0"

ATLAS_MODULES: tuple[dict[str, Any], ...] = (
    {
        "id": "M1",
        "domain": "ontic",
        "name": "成分与配方",
        "en": "Composition",
        "coordinate": "Composition",
        "short_desc": "纯物质、合金牌号、正极前驱体与化学配方体系",
        "boundary_summary": "聚焦材料本身的名义成分、配比体系、化学分子/相组成与原料牌号标识。",
        "negative_boundary": "不包含制备工艺路线、设备参数（M2）、微观形貌（M3）及表征实验记录（M6–M8）。",
        "reuse": ("chebi:ChemicalEntity", "chebi:Role"),
        "standard_anchors": ("ChEBI / IOF MaterialEntity", "chebi:ChemicalEntity", "chebi:Role"),
        "blank_summary": "工业多组分配方 / 掺杂配比 / 前驱体体系 / 牌号成分区间",
    },
    {
        "id": "M2",
        "domain": "ontic",
        "name": "制备与工艺",
        "en": "Process",
        "coordinate": "Process",
        "short_desc": "热处理、烧结、锻造、铸造、合成等工艺步骤与工况参数",
        "boundary_summary": "聚焦材料合成、加工与制造路线、工序顺序、工况条件（温压气氛时间）及工装动作。",
        "negative_boundary": "不包含化学配方本体（M1）、成品晶体微观结构（M3）、服役失效表现（M5）及表征检测仪器/测试过程/观测数据（M6–M8）。",
        "reuse": ("iof:ManufacturingProcess",),
        "standard_anchors": ("IOF ManufacturingProcess", "QUDT Parameter"),
        "blank_summary": "材料物化工艺参数（烧结温区曲线 / 气氛 / 热处理制度）",
    },
    {
        "id": "M3",
        "domain": "ontic",
        "name": "多尺度结构",
        "en": "Structure",
        "coordinate": "Structure",
        "short_desc": "晶格相变、晶粒尺度、孔隙率、界面相与微观组织",
        "boundary_summary": "聚焦原子/分子、晶体相、微米晶粒组织、界面形貌与宏观构件的多尺度空间构型。",
        "negative_boundary": "不包含如何制备该结构（M2）、宏观力学/电化学性能指标（M4）或表征电镜设备本身（M6）。",
        "reuse": ("cif:CrystalStructure", "cif:UnitCell", "cif:SpaceGroup", "cif:AtomSite"),
        "standard_anchors": ("CIF CrystalStructure", "cif:UnitCell", "cif:SpaceGroup", "cif:AtomSite"),
        "blank_summary": "微观/介观组织（金相 / 晶粒度 / 粒径形貌 / 孔隙率 / 界面）",
    },
    {
        "id": "M4",
        "domain": "ontic",
        "name": "本征性能",
        "en": "Property",
        "coordinate": "Property",
        "short_desc": "屈服强度、电导率、克容量等材料固有物理化学能力",
        "boundary_summary": "聚焦材料在标准态下的力学、电化学、热学、腐蚀敏感性等本征可量化能力。",
        "negative_boundary": "不包含实际终端服役耐久退化（M5）、测试步骤（M7）及原始测试曲线数据集（M8）。",
        "reuse": ("qudt:QuantityKind",),
        "standard_anchors": ("QUDT QuantityKind", "EMMO Property"),
        "blank_summary": "工程复合性能指标（3T 压实密度 / 断裂韧性 / 首效等）",
    },
    {
        "id": "M5",
        "domain": "ontic",
        "name": "服役表现",
        "en": "Performance",
        "coordinate": "Performance",
        "short_desc": "实际终端服役工况下的耐久、蠕变、循环寿命与失效事件",
        "boundary_summary": "聚焦材料进入零件/器件实际服役环境后的寿命衰减、疲劳失效、工况安全边际与服役归因。",
        "negative_boundary": "不包含实验室标准态本征物理常数（M4）、配方（M1）或单纯实验室检测流程与常规质量判定（M7/M8）。",
        "reuse": (),
        "standard_anchors": ("L0 纯净留白核心区（行业标准极少覆盖服役因果）",),
        "blank_summary": "服役工况响应 / 衰减与失效演化（行业空白，需完全自建）",
    },
    {
        "id": "M6",
        "domain": "epistemic",
        "name": "工具与手段",
        "en": "MethodTool",
        "coordinate": "CharacterizationInstrument/Method",
        "short_desc": "仪器装置（XRD/TEM/万能试验机）与仿真计算/分析方法",
        "boundary_summary": "聚焦用于观测、检测或计算模拟材料的软硬件手段、传感器、谱仪、显微设备与理论模型。",
        "negative_boundary": "不包含被测材料本身（M1–M5）、一次具体的实验执行事件（M7）或产出的原始谱图数据（M8）。",
        "reuse": (
            "CHAMEO:CharacterizationInstrument",
            "CHAMEO:CharacterizationMethod",
            "CHAMEO:Calibration",
            "SOSA:Sensor",
            "SOSA:Procedure",
        ),
        "standard_anchors": (
            "CHAMEO CharacterizationInstrument / Method / Calibration",
            "SOSA Sensor / Procedure",
        ),
        "blank_summary": "AI 算法模型（Skill / MCP 语义契约与适用边界）",
    },
    {
        "id": "M7",
        "domain": "epistemic",
        "name": "认知活动",
        "en": "CognitiveActivity",
        "coordinate": "CharacterizationMeasurementProcess",
        "short_desc": "具体的表征测试、仿真计算、测量采样与质检判断活动",
        "boundary_summary": "聚焦在特定时间、操作者、样品与仪器参与下实施的测量、表征或数值计算行为（带时空与溯源）。",
        "negative_boundary": "不包含制备加工材料本身的工艺步骤（M2）、仪器设备静态定义（M6）及输出文件/结果（M8）。",
        "reuse": (
            "CHAMEO:Sample",
            "CHAMEO:SamplePreparation",
            "CHAMEO:CharacterizationMeasurementProcess",
            "CHAMEO:DataProcessing",
            "SOSA:Sampling",
            "SOSA:Observation",
            "prov:Activity",
        ),
        "standard_anchors": (
            "CHAMEO Sample / SamplePreparation / CharacterizationMeasurementProcess / DataProcessing",
            "SOSA Sampling / Sample / Observation",
            "PROV-O Activity",
        ),
        "blank_summary": "干实验仿真任务（DFT / MD / AI 推理与工艺寻优活动）",
    },
    {
        "id": "M8",
        "domain": "epistemic",
        "name": "观测数据",
        "en": "ObservationData",
        "coordinate": "QuantityValue/RawData",
        "short_desc": "原始谱图文件、测量结果、标量带单位数值与合规判定报告",
        "boundary_summary": "聚焦认知活动产出的数值结果、单位量纲、谱图/表格数据集、检验证书与质量合格判定记录。",
        "negative_boundary": "不包含材料客观结构与性能定义（M3/M4）、测定流程本身（M7）及测量仪器硬件（M6）。",
        "reuse": (
            "qudt:QuantityValue",
            "qudt:Unit",
            "CHAMEO:RawData",
            "CHAMEO:ProcessedData",
            "SOSA:Result",
            "prov:Entity",
            "prov:Agent",
            "dcat:Dataset",
        ),
        "standard_anchors": (
            "QUDT QuantityValue / Unit",
            "CHAMEO RawData / ProcessedData",
            "SOSA Result",
            "PROV-O Entity / Agent",
            "DCAT Dataset",
        ),
        "blank_summary": "基本完全复用；多模态谱图特征语义解析与行业质检凭证格式按需扩展。",
    },
)

ATLAS_MODULE_IDS: tuple[str, ...] = tuple(m["id"] for m in ATLAS_MODULES)
ATLAS_MODULE_BY_ID: dict[str, dict[str, Any]] = {m["id"]: m for m in ATLAS_MODULES}
_MODULE_ORDER: dict[str, int] = {mid: idx for idx, mid in enumerate(ATLAS_MODULE_IDS)}

# Mapping tables extracted to `atlas_v1_mappings.py` to keep module concise (<= 800 lines).


def normalize_module_id(value: str | None) -> str | None:
    """Accept `M1`..`M8` (case-insensitive), `M2 制备与工艺`, or bare `1`..`8`; else None."""
    if not value or not str(value).strip():
        return None
    raw = str(value).strip().upper()
    if raw.startswith("M") and len(raw) >= 2 and raw[1] in "12345678":
        if len(raw) == 2 or raw[2] in (" ", "·", "-", "_", ":"):
            return f"M{raw[1]}"
    if raw in {"1", "2", "3", "4", "5", "6", "7", "8"}:
        return f"M{raw}"
    return None


def validate_module_id(value: str | None) -> str:
    """Validate optional module id (`""` or `"M1".."M8"`); raise ValueError otherwise."""
    if value is None or not str(value).strip():
        return ""
    norm = normalize_module_id(value)
    if norm is None:
        raise ValueError(f"非法模块编号：{value!r}（仅支持 M1–M8 或空值）")
    return norm


def module_label(module_id: str) -> str:
    mod = ATLAS_MODULE_BY_ID.get(normalize_module_id(module_id) or "")
    return str(mod["name"]) if mod else ""


def module_tag(module_id: str) -> str:
    mid = normalize_module_id(module_id)
    if not mid:
        return ""
    return f"[{mid} {module_label(mid)}]"


def module_definitions() -> list[dict[str, Any]]:
    """Return JSON-safe copy of M1–M8 definitions compatible with both Atlas V1.0 and legacy `/top-modules`."""
    out: list[dict[str, Any]] = []
    for mod in ATLAS_MODULES:
        out.append(
            {
                "id": mod["id"],
                "domain": mod["domain"],
                "name": mod["name"],
                "label": mod["name"],
                "en": mod["en"],
                "en_label": mod["en"],
                "coordinate": mod["coordinate"],
                "short_desc": mod["short_desc"],
                "boundary_summary": mod["boundary_summary"],
                "boundary": mod["boundary_summary"],
                "negative_boundary": mod["negative_boundary"],
                "reuse": list(mod["reuse"]),
                "standard_anchors": list(mod["standard_anchors"]),
                "blank_summary": mod["blank_summary"],
                "blank": mod["blank_summary"] if mod["id"] != "M8" else "",
            }
        )
    return out


def _as_dict_bundle(bundle: dict[str, Any] | OntologyBundle) -> dict[str, Any]:
    if isinstance(bundle, OntologyBundle):
        return bundle.model_dump(mode="json")
    return bundle


def _match_emmo_hint(emmo_refs: list[str]) -> str | None:
    joined = " ".join(str(x) for x in emmo_refs if x).lower()
    if not joined:
        return None
    if "characterisationmeasurementinstrument" in joined or "characterizationinstrument" in joined or "sosa:sensor" in joined:
        return "M6"
    if "chameo:samplepreparation" in joined or "characterisationmeasurementprocess" in joined or "tensiletesting" in joined or "chameo:sample" in joined:
        return "M7"
    if "measurementunit" in joined or "measurementresult" in joined or "hasnumericalpart" in joined or "hasdatavalue" in joined:
        return "M8"
    if "microstructure" in joined or "precipitate" in joined or "crystallinephase" in joined or "cif:" in joined:
        return "M3"
    if "materialsprocessing" in joined or "heattreatment" in joined or "iof:manufacturingprocess" in joined:
        return "M2"
    if "physicalquantity" in joined or "qudt:quantitykind" in joined:
        return "M4"
    if "chebi:" in joined or "emmo:material" in joined or "emmo:workpiece" in joined or "alloydesignation" in joined:
        return "M1"
    return None


def _sort_mids(mids: set[str] | list[str]) -> list[str]:
    return sorted(set(mids), key=lambda m: _MODULE_ORDER.get(m, 99))


def _classify_single_entity(
    ent: dict[str, Any],
    ancestors: list[str],
    entity_by_code: dict[str, dict[str, Any]],
    default_module: str = "",
) -> list[str]:
    code = str(ent.get("code") or "").strip()
    mod_raw = str(ent.get("module") or "").strip()
    name = str(ent.get("name") or "").strip()
    emmo_refs = ent.get("emmo_refs") or []

    explicit_mod = normalize_module_id(mod_raw)
    if explicit_mod:
        return [explicit_mod]
    if code in _EXPLICIT_CODE_MODULE:
        return list(_EXPLICIT_CODE_MODULE[code])

    # Check ancestor explicit codes (e.g., subclasses of E43b6c32fad 检测活动 or E9824f8ef60 检测设备)
    for anc in ancestors[1:]:
        if anc in _EXPLICIT_CODE_MODULE:
            return list(_EXPLICIT_CODE_MODULE[anc])

    emmo_hit = _match_emmo_hint(emmo_refs)
    if emmo_hit:
        return [emmo_hit]

    if mod_raw in LEGACY_MODULE_MAP:
        # Refine alu/lfp `设备` by checking explicit test/instrument keywords
        if mod_raw == "设备" and any(k in name for k in ("测试", "分析仪", "检测", "衍射", "光谱", "电镜", "测量系统")):
            return ["M6"]
        return [LEGACY_MODULE_MAP[mod_raw]]

    hay = f"{mod_raw} {name}"
    for kw, mid in sorted(_TERM_NAME_KEYWORDS, key=lambda kv: -len(kv[0])):
        if kw in hay:
            return [mid]

    # Inherit from parent if still unresolved
    for anc in ancestors[1:]:
        anc_ent = entity_by_code.get(anc) or {}
        anc_mod = normalize_module_id(anc_ent.get("module"))
        if anc_mod:
            return [anc_mod]

    if default_module:
        return [default_module]
    return ["M1"]


def _classify_dependent_term(
    term: dict[str, Any],
    related_codes: list[str],
    entity_assignments: dict[str, list[str]],
    *,
    is_parameter: bool = False,
    default_module: str = "",
) -> list[str]:
    code = str(term.get("code") or "").strip()
    mod_raw = str(term.get("module") or "").strip()
    name = str(term.get("name") or "").strip()
    defn = str(term.get("definition") or "").strip()

    explicit_mod = normalize_module_id(mod_raw)
    if explicit_mod:
        return [explicit_mod]
    if code in _EXPLICIT_CODE_MODULE:
        return list(_EXPLICIT_CODE_MODULE[code])

    # Keyword pass on name first for parameters & domain-specific relations/attributes
    if is_parameter:
        for kw, mid in sorted(_TERM_NAME_KEYWORDS, key=lambda kv: -len(kv[0])):
            if kw in name:
                return [mid]
        if mod_raw in LEGACY_MODULE_MAP:
            return [LEGACY_MODULE_MAP[mod_raw]]
        return [default_module or "M4"]

    # Relations & properties: propagate from connected/owner entities when meaningful
    propagated: Counter[str] = Counter()
    for rc in related_codes:
        for mid in entity_assignments.get(rc, []):
            propagated[mid] += 1

    if propagated:
        top_count = max(propagated.values())
        winners = _sort_mids([m for m, c in propagated.items() if c == top_count])
        # Keep primary winner + secondary if tied (cap at 2)
        return winners[:2]

    hay = f"{mod_raw} {name} {defn[:40]}"
    for kw, mid in sorted(_TERM_NAME_KEYWORDS, key=lambda kv: -len(kv[0])):
        if kw in hay:
            return [mid]
    if mod_raw in LEGACY_MODULE_MAP:
        return [LEGACY_MODULE_MAP[mod_raw]]
    return [default_module or "M8"]


def classify_bundle_atlas_modules(
    bundle: dict[str, Any] | OntologyBundle,
) -> tuple[dict[str, list[str]], dict[str, str], dict[str, int]]:
    """Deterministically assign every term in `bundle` to Ontology Atlas V1.0 M1–M8 modules.

    Returns `(atlas_module_assignments, atlas_primary_module, atlas_module_counts)`.
    Legacy `steel`, `alu`, `lfp` bundles strictly keep `M5 == 0`.
    """
    raw = _as_dict_bundle(bundle)
    meta = raw.get("metadata") if isinstance(raw.get("metadata"), dict) else {}
    target_mod = normalize_module_id(str(meta.get("target_module_id") or "")) or ""

    entities = [e for e in (raw.get("entity_types") or []) if isinstance(e, dict)]
    entity_by_code = {str(e.get("code") or ""): e for e in entities if e.get("code")}
    parent_map = {str(e.get("code")): e.get("parent") for e in entities if e.get("code")}

    def _ancestors(code: str) -> list[str]:
        chain: list[str] = []
        seen: set[str] = set()
        curr: str | None = code
        while curr and curr not in seen:
            seen.add(curr)
            chain.append(curr)
            p = parent_map.get(curr)
            curr = str(p) if p else None
        return chain

    assignments: dict[str, list[str]] = {}
    primary: dict[str, str] = {}
    counts: dict[str, int] = {mid: 0 for mid in ATLAS_MODULE_IDS}
    entity_assignments: dict[str, list[str]] = {}

    for ent in entities:
        code = str(ent.get("code") or "").strip()
        if not code:
            continue
        mids = _classify_single_entity(ent, _ancestors(code), entity_by_code, target_mod)
        entity_assignments[code] = mids
        assignments[code] = mids
        primary[code] = mids[0]
        if ent.get("lifecycle_status") != "deprecated":
            counts[mids[0]] += 1

    for rel in raw.get("relation_types") or []:
        if not isinstance(rel, dict) or not rel.get("code"):
            continue
        code = str(rel["code"]).strip()
        related = [str(x) for x in (rel.get("source") or []) + (rel.get("target") or []) if x]
        mids = _classify_dependent_term(rel, related, entity_assignments, default_module=target_mod)
        assignments[code] = mids
        primary[code] = mids[0]
        if rel.get("lifecycle_status") != "deprecated":
            counts[mids[0]] += 1

    for prop in raw.get("properties") or []:
        if not isinstance(prop, dict) or not prop.get("code"):
            continue
        code = str(prop["code"]).strip()
        owners = [str(x) for x in (prop.get("owners") or []) if x]
        mids = _classify_dependent_term(prop, owners, entity_assignments, default_module=target_mod)
        assignments[code] = mids
        primary[code] = mids[0]
        if prop.get("lifecycle_status") != "deprecated":
            counts[mids[0]] += 1

    for param in raw.get("parameter_catalog") or []:
        if not isinstance(param, dict) or not param.get("code"):
            continue
        code = str(param["code"]).strip()
        owners = [str(x) for x in (param.get("owners") or []) if x]
        mids = _classify_dependent_term(
            param, owners, entity_assignments, is_parameter=True, default_module=target_mod
        )
        assignments[code] = mids
        primary[code] = mids[0]
        if param.get("lifecycle_status") != "deprecated":
            counts[mids[0]] += 1

    return assignments, primary, counts


def filter_bundle_term_codes_by_module(
    bundle: dict[str, Any] | OntologyBundle,
    module_id: str,
) -> set[str]:
    """Return all active term codes whose assignment includes `module_id`."""
    mid = normalize_module_id(module_id)
    if not mid:
        return set()
    assignments, _primary, _counts = classify_bundle_atlas_modules(bundle)
    return {code for code, mids in assignments.items() if mid in mids}


def _resolve_head_version(domain: dict[str, Any]) -> str:
    head = str(domain.get("head_version") or "").strip()
    if head:
        return head
    versions = [str(v) for v in (domain.get("release_versions") or []) if v]
    return versions[-1] if versions else ""


def build_panorama_coverage(data_dir: Path) -> dict[str, Any]:
    """Build exact `PanoramaCoverageResponse` JSON across all registered domains."""
    domains = list_domains(data_dir)
    cards_by_module: dict[str, list[dict[str, Any]]] = {mid: [] for mid in ATLAS_MODULE_IDS}
    mounted_matrix: dict[str, dict[str, int]] = {}

    for dom in domains:
        did = str(dom.get("id") or "").strip()
        if not did:
            continue
        dname = str(dom.get("display_name") or did).strip()
        ver = _resolve_head_version(dom)
        row_counts: dict[str, int] = {mid: 0 for mid in ATLAS_MODULE_IDS}
        mounted_matrix[did] = row_counts
        if not ver:
            continue
        try:
            bundle = read_release_bundle(data_dir, did, ver)
        except (FileNotFoundError, ValueError):
            continue

        _assignments, primary, counts = classify_bundle_atlas_modules(bundle)
        placeholder_ids = {s.id for s in bundle.sources if s.id.upper() == "S0" or s.kind == "project_design"}

        for mid in ATLAS_MODULE_IDS:
            term_count = int(counts.get(mid, 0))
            row_counts[mid] = term_count
            if term_count <= 0:
                continue

            ents = [e for e in bundle.entity_types if e.lifecycle_status != "deprecated" and primary.get(e.code) == mid]
            rels = [r for r in bundle.relation_types if r.lifecycle_status != "deprecated" and primary.get(r.code) == mid]
            props = [p for p in bundle.properties if p.lifecycle_status != "deprecated" and primary.get(p.code) == mid]
            params = [pm for pm in bundle.parameter_catalog if pm.lifecycle_status != "deprecated" and primary.get(pm.code) == mid]

            cited_sids: set[str] = set()
            for grp in (ents, rels, props, params):
                for term in grp:
                    for ev in term.evidence:
                        if ev.source_id and ev.source_id not in placeholder_ids:
                            cited_sids.add(ev.source_id)

            top_candidates = [e.name for e in ents if e.name] + [pm.name for pm in params if pm.name]
            top_terms: list[str] = []
            for tn in top_candidates:
                if tn not in top_terms:
                    top_terms.append(tn)
                if len(top_terms) >= 4:
                    break

            mod_name = ATLAS_MODULE_BY_ID[mid]["name"]
            summary = f"含 {len(ents)} 实体 / {len(rels)} 关系 / {len(params)} 指标，引用 {len(cited_sids)} 份文献。"
            cards_by_module[mid].append(
                {
                    "domain_id": did,
                    "domain_name": dname,
                    "version": ver,
                    "module_id": mid,
                    "module_name": mod_name,
                    "entity_count": len(ents),
                    "relation_count": len(rels),
                    "parameter_count": len(params),
                    "document_count": len(cited_sids),
                    "term_count": term_count,
                    "summary": summary,
                    "top_terms": top_terms,
                }
            )

    modules_out: list[dict[str, Any]] = []
    for mod in ATLAS_MODULES:
        mid = mod["id"]
        cards = cards_by_module[mid]
        modules_out.append(
            {
                "module_id": mid,
                "module_name": mod["name"],
                "module_en": mod["en"],
                "domain": mod["domain"],
                "short_desc": mod["short_desc"],
                "mounted_count": len(cards),
                "cards": cards,
                "is_unbuilt": len(cards) == 0,
            }
        )

    return {
        "schema_version": SCHEMA_VERSION,
        "architecture_name": ARCHITECTURE_NAME,
        "modules": modules_out,
        "mounted_matrix": mounted_matrix,
    }


__all__ = [
    "ARCHITECTURE_NAME",
    "ATLAS_MODULES",
    "ATLAS_MODULE_BY_ID",
    "ATLAS_MODULE_IDS",
    "AtlasDomainRow",
    "AtlasModuleId",
    "LEGACY_MODULE_MAP",
    "MODULE_NAME_KEYWORDS",
    "SCHEMA_VERSION",
    "build_panorama_coverage",
    "classify_bundle_atlas_modules",
    "filter_bundle_term_codes_by_module",
    "module_definitions",
    "module_label",
    "module_tag",
    "normalize_module_id",
    "validate_module_id",
]
