"""Canonical Ontology Atlas V1.0 (M1–M8) definitions, pure domain-agnostic classifier, and coverage builder.

Single authoritative source of truth shared across Panorama, Atlas, Builder, and QA:
- OnticDomain (C-PSPP): M1–M5
- EpistemicDomain:      M6–M8

This module lives in `meta_schema` and MUST stay completely pure (zero imports from
upper runtime layers such as extraction, QA, or API). Domain-specific overrides belong
in optional data-repo declarative files (`domains/<domain_id>/atlas-v1-mapping.json`),
loaded by upper-layer data-repo loaders and passed via `mapping_spec`.
"""

from __future__ import annotations

from collections import Counter
from typing import Any, Literal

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
        "short_desc": "纯物质、牌号、前驱体与化学配方体系",
        "boundary_summary": "聚焦材料本身的名义成分、配比体系、化学分子/相组成与原料牌号标识。",
        "negative_boundary": "不包含制备工艺路线、设备参数、微观形貌及表征实验记录。",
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
        "short_desc": "合成、加工、制造步骤与工况控制参数",
        "boundary_summary": "聚焦材料合成、加工与制造路线、工序顺序、工况条件（温压气氛时间）及工装动作。",
        "negative_boundary": "不包含化学配方本体、成品晶体微观结构、服役失效表现及表征检测仪器/测试过程/观测数据。",
        "reuse": ("iof:ManufacturingProcess",),
        "standard_anchors": ("IOF ManufacturingProcess", "QUDT Parameter"),
        "blank_summary": "材料物化工艺参数（温区曲线 / 气氛 / 热加工制度）",
    },
    {
        "id": "M3",
        "domain": "ontic",
        "name": "多尺度结构",
        "en": "Structure",
        "coordinate": "Structure",
        "short_desc": "晶格相变、晶粒尺度、孔隙率、界面相与微观组织",
        "boundary_summary": "聚焦原子/分子、晶体相、微米晶粒组织、界面形貌与宏观构件的多尺度空间构型。",
        "negative_boundary": "不包含如何制备该结构、宏观本征性能指标或表征设备本身。",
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
        "short_desc": "材料在标准态下的固有物理化学与力学能力",
        "boundary_summary": "聚焦材料在标准态下的物理、化学、力学、电磁、热学等本征可量化能力。",
        "negative_boundary": "不包含实际终端服役耐久退化、测试步骤及原始测试曲线数据集。",
        "reuse": ("qudt:QuantityKind",),
        "standard_anchors": ("QUDT QuantityKind", "EMMO Property"),
        "blank_summary": "工程复合性能指标（需领域自建构效规则与指标体系）",
    },
    {
        "id": "M5",
        "domain": "ontic",
        "name": "服役表现",
        "en": "Performance",
        "coordinate": "Performance",
        "short_desc": "实际终端服役工况下的耐久、蠕变、循环寿命与失效事件",
        "boundary_summary": "聚焦材料进入零件/器件实际服役环境后的寿命衰减、疲劳失效、工况安全边际与服役归因。",
        "negative_boundary": "不包含实验室标准态本征物理常数、配方或单纯实验室检测流程与常规质量判定。",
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
        "short_desc": "表征测量仪器装置、传感器与计算分析方法/模型",
        "boundary_summary": "聚焦用于观测、检测或计算模拟材料的软硬件手段、传感器、谱仪、显微设备与理论模型。",
        "negative_boundary": "不包含被测材料本身、一次具体的实验执行事件或产出的原始谱图数据。",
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
        "short_desc": "具体的表征测试、仿真计算、测量采样与检验活动",
        "boundary_summary": "聚焦在特定时间、操作者、样品与仪器参与下实施的测量、表征或数值计算行为（带时空与溯源）。",
        "negative_boundary": "不包含制备加工材料本身的工艺步骤、仪器设备静态定义及输出文件/结果。",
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
        "negative_boundary": "不包含材料客观结构与性能定义、测定流程本身及测量仪器硬件。",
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

# Pure generic Ontology Atlas V1.0 (C-PSPP ⊥ Epistemic) semantic stem rules.
# Strictly cross-industry: ZERO domain-specific entity codes or material metric names.
_GENERIC_ENTITY_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    # M6: Instruments, analytical tools, software & models
    (
        "M6",
        (
            "仪器", "检测设备", "测试设备", "分析仪", "测量系统", "测试系统",
            "衍射仪", "光谱仪", "显微镜", "电镜", "试验机", "传感器",
            "软件版本", "模型或公式", "设备类别", "设备类型", "工具与手段",
            "方法规范", "方法规程", "算法模型", "仪器装置",
        ),
    ),
    # M8: Observation records, datasets, units, specs, documents, judgments & agents
    (
        "M8",
        (
            "数据集", "原始数据", "处理后数据", "观测数据", "检测结果", "测量结果",
            "量及结果", "量值表示", "计量单位", "统计汇总", "不确定度", "合格判定",
            "不合格判定", "质量判定", "质量评价", "质量要求", "质量处置", "处置记录",
            "验收判据", "判定规则", "数值比较", "复验规则", "取样定额", "指标边界",
            "参数定义", "参数要求", "供给能力", "科学陈述", "研究结论", "证据",
            "规范文件", "研究文献", "检验文件", "标准版本", "标准条款", "标准转引",
            "文件", "订货协议", "协议", "结果组", "组织机构", "操作人员", "责任主体",
            "手册", "来源", "缺陷类型概念", "预防改进", "观察记录", "评定", "评级",
            "失效事件记录", "失效事件",
        ),
    ),
    # M7: Epistemic activities & specimen entities (CHAMEO Sample / Observation / Activity)
    (
        "M7",
        (
            "取样", "制样", "留样", "采样", "表征执行", "表征活动", "表征过程",
            "检测活动", "检验活动", "缺陷检验", "实验执行", "试验执行", "分析执行",
            "测量过程", "仿真执行", "计算执行", "数值模拟", "复验执行", "校准活动",
            "放行活动", "偏差处置", "原因分析", "环境评价", "视野", "样品", "试样",
            "恒流充放电", "循环测试", "来料检验", "认知活动",
        ),
    ),
    # M5: Actual end-use field service performance (NOT generic lab quality/inspection)
    (
        "M5",
        ("服役表现", "服役失效", "在役衰减", "服役寿命", "退役", "长期服役", "蠕变失效", "疲劳寿命"),
    ),
    # M3: Multi-scale structure, phases, spatial regions, particles, interfaces & defects
    (
        "M3",
        (
            "空间区域", "多尺度结构", "组织描述", "组织组元", "显微组织", "微观组织",
            "晶相", "晶粒", "晶界", "晶胞", "晶体", "物相", "相组成", "析出相",
            "界面", "表面", "形貌", "孔隙", "空间成分", "金属间化合物", "氧化膜",
            "颗粒", "团聚体", "夹杂", "接头", "焊缝", "热影响区", "缺欠", "缺陷",
            "包覆层", "镀层", "涂层", "连接表面",
        ),
    ),
    # M4: Intrinsic properties, quantity kinds & dimension signatures
    (
        "M4",
        ("量种", "量纲", "本征性能", "固有性能", "物理量", "力学性能", "本征能力"),
    ),
    # M2: Manufacturing / preparation processes, lines, zones & operating conditions
    (
        "M2",
        (
            "工艺", "工序", "制备", "制造", "加工", "热处理", "修补", "清洁", "维护",
            "设备运行", "生产线", "设备区域", "工装", "条件", "环境记录", "物料流",
            "流程", "路线",
        ),
    ),
    # M1: Material substances, compositions, formulations, batches & grades
    (
        "M1",
        ("材料", "化学", "成分", "配方", "配比", "原料", "前驱体", "牌号", "批次", "炉号", "工件", "产品", "对象"),
    ),
)

_GENERIC_PARAMETER_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("M1", ("质量分数", "含量", "组分", "元素", "水分", "杂质", "装入", "配比", "配方", "成分", "厚度范围", "宽度范围")),
    ("M3", ("孔", "粒径", "颗粒", "表面积", "厚度", "长度", "宽度", "直径", "深度", "晶粒", "再结晶", "相分数", "体积分数", "数量", "覆盖比例", "尺寸")),
    ("M4", ("强度", "硬度", "韧性", "模量", "密度", "效率", "容量", "电阻", "电导", "伸长", "粗糙", "色差", "当量", "敏感性", "电压", "倍率", "载荷", "吸收功", "性能")),
    ("M7", ("试验温度", "测试温度", "循环次数", "取样", "测定")),
    ("M8", ("峰位", "峰强", "强度比", "偏差", "不良率", "合格率", "比例", "不确定度", "量值")),
    ("M2", ("温度", "时间", "速率", "速度", "压力", "压差", "流量", "能耗", "电功率", "电能", "电压", "电流", "浓度", "张力", "间隙", "过热度", "液位", "拉率", "热输入", "固含", "黏度", "消耗", "比", "质量", "力")),
)


def normalize_module_id(value: str | None) -> str | None:
    """Accept `M1`..`M8` (case-insensitive), `M2 制备与工艺`, pure Chinese name `制备与工艺`, or bare `1`..`8`; else None."""
    if not value or not str(value).strip():
        return None
    stripped = str(value).strip()
    raw = stripped.upper()
    if raw.startswith("M") and len(raw) >= 2 and raw[1] in "12345678":
        if (
            len(raw) == 2
            or raw[2] in (" ", "·", "-", "_", ":")
            or "\u4e00" <= stripped[2] <= "\u9fff"
        ):
            return f"M{raw[1]}"
    if raw in {"1", "2", "3", "4", "5", "6", "7", "8"}:
        return f"M{raw}"
    for mod in ATLAS_MODULES:
        if stripped == mod["name"]:
            return str(mod["id"])
    return None


def validate_module_id(value: str | None) -> str:
    """Validate optional module id (`""` or `"M1".."M8"`) for legacy read/migration paths."""
    if value is None or not str(value).strip():
        return ""
    norm = normalize_module_id(value)
    if norm is None:
        raise ValueError(f"非法模块编号：{value!r}（仅支持 M1–M8 或空值）")
    return norm


def require_valid_module_id(value: str | None) -> str:
    """Strictly require a non-empty `M1..M8` module id for legacy single-module callers."""
    if value is None or not str(value).strip():
        raise ValueError("必须显式选择并锁定至少 1 个所属模块（M1–M8）。")
    norm = normalize_module_id(value)
    if norm is None:
        raise ValueError(f"非法模块编号：{value!r}（仅支持 M1–M8）")
    return norm


def normalize_module_ids(
    values: list[str] | tuple[str, ...] | str | None = None,
    fallback_id: str | None = None,
) -> list[str]:
    """Normalize a list or comma/plus-separated string of `M1..M8` ids in canonical order."""
    raw_items: list[str] = []
    if isinstance(values, str):
        raw_items.extend(part.strip() for part in values.replace("+", ",").split(",") if part.strip())
    elif values is not None:
        raw_items.extend(str(v).strip() for v in values if v is not None and str(v).strip())
    if not raw_items and fallback_id and str(fallback_id).strip():
        raw_items.extend(part.strip() for part in str(fallback_id).replace("+", ",").split(",") if part.strip())
    found: set[str] = set()
    for raw in raw_items:
        norm = normalize_module_id(raw)
        if norm:
            found.add(norm)
    return [mid for mid in ATLAS_MODULE_IDS if mid in found]


def require_valid_module_ids(
    values: list[str] | tuple[str, ...] | None = None,
    fallback_id: str | None = None,
) -> list[str]:
    """Strictly validate 1..8 module ids (`M1..M8`), deduplicated in canonical order."""
    raw_items: list[str] = []
    if values is not None:
        raw_items = [str(v).strip() for v in values if v is not None and str(v).strip()]
    elif fallback_id is not None and str(fallback_id).strip():
        raw_items = [part.strip() for part in str(fallback_id).replace("+", ",").split(",") if part.strip()]
    if not raw_items:
        raise ValueError("必须至少勾选 1 个所属模块（M1–M8），支持 1～8 个模块灵活组合。")
    found: set[str] = set()
    for raw in raw_items:
        norm = normalize_module_id(raw)
        if norm is None:
            raise ValueError(f"非法模块编号：{raw!r}（仅支持 M1–M8）")
        found.add(norm)
    return [mid for mid in ATLAS_MODULE_IDS if mid in found]


def module_label(module_id: str) -> str:
    mod = ATLAS_MODULE_BY_ID.get(normalize_module_id(module_id) or "")
    return str(mod["name"]) if mod else ""


def module_tag(module_id: str) -> str:
    mid = normalize_module_id(module_id)
    if not mid:
        return ""
    return f"[{module_label(mid)}]"


def module_definitions() -> list[dict[str, Any]]:
    """Return JSON-safe copy of canonical M1–M8 definitions."""
    out: list[dict[str, Any]] = []
    for mod in ATLAS_MODULES:
        out.append(
            {
                "id": mod["id"],
                "domain": mod["domain"],
                "name": mod["name"],
                "en": mod["en"],
                "coordinate": mod["coordinate"],
                "short_desc": mod["short_desc"],
                "boundary_summary": mod["boundary_summary"],
                "negative_boundary": mod["negative_boundary"],
                "reuse": list(mod["reuse"]),
                "standard_anchors": list(mod["standard_anchors"]),
                "blank_summary": mod["blank_summary"],
            }
        )
    return out


def _as_dict_bundle(bundle: dict[str, Any] | OntologyBundle) -> dict[str, Any]:
    if isinstance(bundle, OntologyBundle):
        return bundle.model_dump(mode="json")
    return bundle


def _match_standard_refs(refs: list[str]) -> str | None:
    joined = " ".join(str(x) for x in refs if x).lower()
    if not joined:
        return None
    if any(t in joined for t in ("characterisationmeasurementinstrument", "characterizationinstrument", "characterizationmethod", "sosa:sensor", "sosa:procedure", "calibration")):
        return "M6"
    if any(t in joined for t in ("chameo:samplepreparation", "characterisationmeasurementprocess", "chameo:sample", "sosa:sampling", "sosa:observation", "prov:activity", "testing")):
        return "M7"
    if any(t in joined for t in ("measurementunit", "measurementresult", "quantityvalue", "rawdata", "processeddata", "sosa:result", "dcat:dataset", "prov:entity", "prov:agent", "hasnumericalpart", "hasdatavalue")):
        return "M8"
    if any(t in joined for t in ("microstructure", "precipitate", "crystallinephase", "crystalstructure", "cif:")):
        return "M3"
    if any(t in joined for t in ("materialsprocessing", "heattreatment", "iof:manufacturingprocess", "manufacturingprocess")):
        return "M2"
    if any(t in joined for t in ("physicalquantity", "qudt:quantitykind", "quantitykind")):
        return "M4"
    if any(t in joined for t in ("chebi:", "emmo:material", "emmo:workpiece", "alloydesignation", "chemicalsubstance", "chemicalcomposition")):
        return "M1"
    return None


def _sort_mids(mids: set[str] | list[str]) -> list[str]:
    return sorted(set(mids), key=lambda m: _MODULE_ORDER.get(m, 99))


def _apply_mapping_spec_override(
    term: dict[str, Any],
    mapping_spec: dict[str, Any] | None,
) -> list[str] | None:
    if not isinstance(mapping_spec, dict):
        return None
    code = str(term.get("code") or "").strip()
    mod_raw = str(term.get("module") or "").strip()
    name = str(term.get("name") or "").strip()

    code_overrides = mapping_spec.get("code_overrides") or {}
    if code and code in code_overrides:
        raw_val = code_overrides[code]
        vals = raw_val if isinstance(raw_val, list) else [raw_val]
        norm = [m for m in (normalize_module_id(str(v)) for v in vals) if m]
        if norm:
            return norm

    mod_map = mapping_spec.get("module_map") or {}
    if mod_raw and mod_raw in mod_map:
        m = normalize_module_id(str(mod_map[mod_raw]))
        if m:
            return [m]

    kw_rules = mapping_spec.get("keyword_rules") or []
    hay = f"{mod_raw} {name}"
    for rule in kw_rules:
        if isinstance(rule, dict):
            kw = str(rule.get("keyword") or "")
            m = normalize_module_id(str(rule.get("module_id") or ""))
            if kw and m and kw in hay:
                return [m]
    return None


def _match_generic_keywords(
    text: str,
    rules: tuple[tuple[str, tuple[str, ...]], ...],
) -> str | None:
    if not text:
        return None
    for mid, kws in rules:
        if any(kw in text for kw in kws):
            return mid
    return None


def _classify_single_entity(
    ent: dict[str, Any],
    ancestors: list[str],
    entity_by_code: dict[str, dict[str, Any]],
    *,
    mapping_spec: dict[str, Any] | None = None,
    default_module: str = "",
) -> list[str]:
    mod_raw = str(ent.get("module") or "").strip()
    name = str(ent.get("name") or "").strip()
    defn = str(ent.get("definition") or "").strip()
    refs = list(ent.get("emmo_refs") or []) + list(ent.get("upstream_refs") or [])

    explicit_mod = normalize_module_id(mod_raw)
    if explicit_mod:
        return [explicit_mod]

    override = _apply_mapping_spec_override(ent, mapping_spec)
    if override:
        return override

    ref_hit = _match_standard_refs(refs)
    if ref_hit:
        return [ref_hit]

    # Check entity name first (most specific), then module tag
    name_hit = _match_generic_keywords(name, _GENERIC_ENTITY_RULES)
    if name_hit:
        return [name_hit]

    mod_hit = _match_generic_keywords(mod_raw, _GENERIC_ENTITY_RULES)
    if mod_hit:
        # Refine equipment concepts carrying analytical/testing definitions into M6
        if mod_hit == "M2" and any(k in defn for k in ("检测", "测量", "表征", "分析仪", "衍射", "光谱", "电镜")) and "设备" in name:
            return ["M6"]
        return [mod_hit]

    # Inherit from closest resolved ancestor in taxonomy
    for anc in ancestors[1:]:
        anc_ent = entity_by_code.get(anc) or {}
        anc_override = _apply_mapping_spec_override(anc_ent, mapping_spec)
        if anc_override:
            return anc_override
        anc_mod = normalize_module_id(anc_ent.get("module"))
        if anc_mod:
            return [anc_mod]
        anc_hit = _match_generic_keywords(str(anc_ent.get("name") or ""), _GENERIC_ENTITY_RULES)
        if anc_hit:
            return [anc_hit]

    defn_hit = _match_generic_keywords(defn[:60], _GENERIC_ENTITY_RULES)
    if defn_hit:
        return [defn_hit]

    if default_module:
        return [default_module]
    return ["M1"]


def _classify_dependent_term(
    term: dict[str, Any],
    related_codes: list[str],
    entity_assignments: dict[str, list[str]],
    *,
    is_parameter: bool = False,
    mapping_spec: dict[str, Any] | None = None,
    default_module: str = "",
) -> list[str]:
    mod_raw = str(term.get("module") or "").strip()
    name = str(term.get("name") or "").strip()
    defn = str(term.get("definition") or "").strip()

    explicit_mod = normalize_module_id(mod_raw)
    if explicit_mod:
        return [explicit_mod]

    override = _apply_mapping_spec_override(term, mapping_spec)
    if override:
        return override

    if is_parameter:
        # Check name first against generic parameter dimension stems
        p_hit = _match_generic_keywords(name, _GENERIC_PARAMETER_RULES)
        if p_hit:
            return [p_hit]
        d_hit = _match_generic_keywords(defn[:50], _GENERIC_PARAMETER_RULES)
        if d_hit:
            return [d_hit]
        mod_hit = _match_generic_keywords(mod_raw, _GENERIC_ENTITY_RULES)
        if mod_hit:
            return [mod_hit]
        return [default_module or "M4"]

    # Relations & properties: propagate from connected/owner entities
    propagated: Counter[str] = Counter()
    for rc in related_codes:
        for mid in entity_assignments.get(rc, []):
            propagated[mid] += 1

    if propagated:
        top_count = max(propagated.values())
        winners = _sort_mids([m for m, c in propagated.items() if c == top_count])
        return winners[:2]

    hay_hit = _match_generic_keywords(f"{mod_raw} {name} {defn[:40]}", _GENERIC_ENTITY_RULES)
    if hay_hit:
        return [hay_hit]
    return [default_module or "M8"]


def classify_bundle_atlas_modules(
    bundle: dict[str, Any] | OntologyBundle,
    mapping_spec: dict[str, Any] | None = None,
) -> tuple[dict[str, list[str]], dict[str, str], dict[str, int]]:
    """Deterministically assign every term in `bundle` to Ontology Atlas V1.0 M1–M8 modules.

    Pure function: accepts optional declarative `mapping_spec` loaded from the data repo.
    Returns `(atlas_module_assignments, atlas_primary_module, atlas_module_counts)`.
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
        mids = _classify_single_entity(
            ent,
            _ancestors(code),
            entity_by_code,
            mapping_spec=mapping_spec,
            default_module=target_mod,
        )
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
        mids = _classify_dependent_term(
            rel,
            related,
            entity_assignments,
            mapping_spec=mapping_spec,
            default_module=target_mod,
        )
        assignments[code] = mids
        primary[code] = mids[0]
        if rel.get("lifecycle_status") != "deprecated":
            counts[mids[0]] += 1

    for prop in raw.get("properties") or []:
        if not isinstance(prop, dict) or not prop.get("code"):
            continue
        code = str(prop["code"]).strip()
        owners = [str(x) for x in (prop.get("owners") or []) if x]
        mids = _classify_dependent_term(
            prop,
            owners,
            entity_assignments,
            mapping_spec=mapping_spec,
            default_module=target_mod,
        )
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
            param,
            owners,
            entity_assignments,
            is_parameter=True,
            mapping_spec=mapping_spec,
            default_module=target_mod,
        )
        assignments[code] = mids
        primary[code] = mids[0]
        if param.get("lifecycle_status") != "deprecated":
            counts[mids[0]] += 1

    return assignments, primary, counts


def filter_bundle_term_codes_by_module(
    bundle: dict[str, Any] | OntologyBundle,
    module_id: str,
    mapping_spec: dict[str, Any] | None = None,
) -> set[str]:
    """Return all active term codes whose assignment includes `module_id`."""
    mid = normalize_module_id(module_id)
    if not mid:
        return set()
    assignments, _primary, _counts = classify_bundle_atlas_modules(bundle, mapping_spec=mapping_spec)
    return {code for code, mids in assignments.items() if mid in mids}


def build_panorama_coverage_from_entries(entries: list[dict[str, Any]]) -> dict[str, Any]:
    """Pure builder producing exact `PanoramaCoverageResponse` JSON from pre-loaded domain bundles."""
    cards_by_module: dict[str, list[dict[str, Any]]] = {mid: [] for mid in ATLAS_MODULE_IDS}
    mounted_matrix: dict[str, dict[str, int]] = {}

    for entry in entries:
        did = str(entry.get("domain_id") or "").strip()
        if not did:
            continue
        dname = str(entry.get("domain_name") or did).strip()
        ver = str(entry.get("version") or "").strip()
        bundle = entry.get("bundle")
        mapping_spec = entry.get("mapping_spec")
        row_counts: dict[str, int] = {mid: 0 for mid in ATLAS_MODULE_IDS}
        mounted_matrix[did] = row_counts
        if bundle is None or not ver:
            continue

        _assignments, primary, counts = classify_bundle_atlas_modules(
            bundle, mapping_spec=mapping_spec
        )
        bundle_obj = bundle if isinstance(bundle, OntologyBundle) else OntologyBundle.model_validate(bundle)
        placeholder_ids = {
            s.id for s in bundle_obj.sources if s.id.upper() == "S0" or s.kind == "project_design"
        }

        for mid in ATLAS_MODULE_IDS:
            term_count = int(counts.get(mid, 0))
            row_counts[mid] = term_count
            if term_count <= 0:
                continue

            ents = [
                e for e in bundle_obj.entity_types
                if e.lifecycle_status != "deprecated" and primary.get(e.code) == mid
            ]
            rels = [
                r for r in bundle_obj.relation_types
                if r.lifecycle_status != "deprecated" and primary.get(r.code) == mid
            ]
            props = [
                p for p in bundle_obj.properties
                if p.lifecycle_status != "deprecated" and primary.get(p.code) == mid
            ]
            params = [
                pm for pm in bundle_obj.parameter_catalog
                if pm.lifecycle_status != "deprecated" and primary.get(pm.code) == mid
            ]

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
    "ARCHITECTURE_NAME", "ATLAS_MODULES", "ATLAS_MODULE_BY_ID", "ATLAS_MODULE_IDS",
    "AtlasDomainRow", "AtlasModuleId", "SCHEMA_VERSION",
    "build_panorama_coverage_from_entries", "classify_bundle_atlas_modules",
    "filter_bundle_term_codes_by_module", "module_definitions", "module_label",
    "module_tag", "normalize_module_id", "normalize_module_ids",
    "require_valid_module_id", "require_valid_module_ids", "validate_module_id",
]
