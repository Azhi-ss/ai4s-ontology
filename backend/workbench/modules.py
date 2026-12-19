"""材料学顶层全景本体 V1.0 的兼容门面：统一委托至权威源 `workbench.meta_schema.atlas_v1`。

历史三套综合包（钢 0.4 / 铝 1.0.0+import.15 / LFP 1.0.0+import.13）的 `ontology.json` 一字不改；
所有 `M1–M8` 定义、确定性映射与平台矩阵均与 `atlas_v1.py` 严格一致，严禁将常规质量/检验模块归入 `M5`。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from workbench.governance.store import list_domains, read_release_bundle
from workbench.meta_schema.atlas_v1 import (
    ATLAS_MODULES as TOP_MODULES,
    ATLAS_MODULE_BY_ID as MODULE_BY_ID,
    ATLAS_MODULE_IDS as MODULE_IDS,
    LEGACY_MODULE_MAP,
    MODULE_NAME_KEYWORDS,
    AtlasDomainRow as ModuleDomain,
    AtlasModuleId as TopModuleId,
    classify_bundle_atlas_modules,
    module_definitions,
    module_label,
    module_tag,
    normalize_module_id,
)


def map_term_to_module(module_field: str | None, name: str = "") -> str | None:
    """Deterministically map one legacy term to `M1`–`M8`.

    Order: explicit `M1..M8` tag → `LEGACY_MODULE_MAP` → `MODULE_NAME_KEYWORDS` (longest first) → None.
    """
    explicit = normalize_module_id(module_field)
    if explicit:
        return explicit
    key = (module_field or "").strip()
    if key in LEGACY_MODULE_MAP:
        return LEGACY_MODULE_MAP[key]
    hay = f"{key} {name}"
    for keyword, mid in sorted(MODULE_NAME_KEYWORDS, key=lambda kv: -len(kv[0])):
        if keyword in hay:
            return mid
    return None


def bundle_module_index(bundle: Any) -> dict[str, dict[str, Any]]:
    """Count a bundle's terms per M1–M8 module using canonical `classify_bundle_atlas_modules`."""
    buckets: dict[str, dict[str, Any]] = {
        mid: {
            "module_id": mid,
            "label": module_label(mid),
            "built": False,
            "term_count": 0,
            "word_count": 0,
            "term_codes": [],
        }
        for mid in MODULE_IDS
    }
    raw = bundle if isinstance(bundle, dict) else bundle.model_dump()
    _assignments, primary, _counts = classify_bundle_atlas_modules(raw)

    for key, is_entity in (
        ("entity_types", True),
        ("relation_types", False),
        ("properties", False),
        ("parameter_catalog", False),
    ):
        for term in raw.get(key) or []:
            it = term if isinstance(term, dict) else dict(term)
            if it.get("lifecycle_status") == "deprecated":
                continue
            code = str(it.get("code") or "")
            mid = primary.get(code)
            if not mid:
                continue
            buckets[mid]["term_count"] += 1
            buckets[mid]["term_codes"].append(code)
            if is_entity:
                buckets[mid]["word_count"] += 1

    for mid in MODULE_IDS:
        buckets[mid]["built"] = buckets[mid]["term_count"] > 0
    return buckets


def _head_version(domain: dict[str, Any]) -> str:
    versions_raw = domain.get("release_versions") or []
    versions = [str(v) for v in versions_raw if isinstance(v, (str, int, float))]
    head = str(domain.get("head_version") or "").strip()
    return head or (versions[-1] if versions else "")


def platform_module_matrix(
    data_dir: Path,
    *,
    module_ids: tuple[str, ...] = MODULE_IDS,
    domain_ids: list[str] | None = None,
) -> dict[str, Any]:
    """Return the `(材料 × M_i)` coverage matrix over all registered domains."""
    domains = list_domains(data_dir)
    if domain_ids is not None:
        wanted = set(domain_ids)
        domains = [d for d in domains if str(d.get("id")) in wanted]

    materials: list[dict[str, Any]] = []
    for dom in domains:
        did = str(dom.get("id") or "").strip()
        if not did:
            continue
        dname = str(dom.get("display_name") or did)
        head = _head_version(dom)
        cells: dict[str, dict[str, Any]] = {
            mid: {
                "module_id": mid,
                "label": module_label(mid),
                "built": False,
                "term_count": 0,
                "word_count": 0,
                "version": "",
            }
            for mid in module_ids
        }
        if head:
            try:
                bundle = read_release_bundle(data_dir, did, head)
            except (FileNotFoundError, ValueError):
                bundle = None
            if bundle is not None:
                index = bundle_module_index(bundle)
                for mid in module_ids:
                    cell = cells[mid]
                    cell["term_count"] = int(index[mid]["term_count"])
                    cell["word_count"] = int(index[mid]["word_count"])
                    cell["built"] = cell["term_count"] > 0
                    if cell["built"]:
                        cell["version"] = head
        materials.append(
            {
                "material_id": did,
                "display_name": dname,
                "head_version": head,
                "modules": cells,
            }
        )
    return {
        "modules": [MODULE_BY_ID[m] for m in module_ids],
        "materials": materials,
    }


def material_module_cells(
    data_dir: Path, domain_id: str, *, version: str | None = None
) -> dict[str, Any]:
    """Per-module term index for one material (used by 本体图谱页顶栏筛选)."""
    domains = list_domains(data_dir)
    dom = next((d for d in domains if str(d.get("id")) == domain_id), None)
    if dom is None:
        raise FileNotFoundError(f"未知领域：{domain_id}")
    ver = version or _head_version(dom)
    if not ver:
        raise FileNotFoundError(f"领域 {domain_id} 尚无发布版本")
    bundle = read_release_bundle(data_dir, domain_id, ver)
    index = bundle_module_index(bundle)
    return {
        "domain_id": domain_id,
        "display_name": str(dom.get("display_name") or domain_id),
        "version": ver,
        "modules": [index[mid] for mid in MODULE_IDS],
    }


MODULE_QUESTION_KEYWORDS: dict[str, tuple[str, ...]] = {
    "M1": ("成分", "配方", "配比", "原料", "前驱体", "掺杂", "牌号", "化学式", "含量", "元素", "组分"),
    "M2": ("工艺", "制备", "合成", "烧结", "退火", "熔炼", "热处理", "干燥", "研磨", "球磨", "混合", "气氛", "温区", "温度曲线", "参数", "工序"),
    "M3": ("结构", "晶粒", "晶界", "粒径", "形貌", "孔隙", "界面", "物相", "金相", "晶体", "组织", "相组成"),
    "M4": ("性能", "强度", "韧性", "硬度", "密度", "容量", "首效", "导电", "导热", "弹性模量", "本征"),
    "M5": ("服役", "失效", "衰减", "寿命", "循环", "疲劳", "腐蚀", "磨损", "工况", "老化", "耐久", "蠕变"),
    "M6": ("表征手段", "检测设备", "仪器", "方法", "设备", "算法", "模型", "校准", "标准方法", "xrd", "sem", "tem"),
    "M7": ("表征", "检测", "检验", "测量", "试验", "分析", "取样", "制样", "仿真", "dft", "md", "寻优"),
    "M8": ("数据", "结果", "量值", "单位", "记录", "图谱", "曲线", "原始数据", "数据集"),
}


def score_modules(question: str) -> dict[str, int]:
    text = (question or "").lower()
    scores: dict[str, int] = {mid: 0 for mid in MODULE_IDS}
    for mid, keywords in MODULE_QUESTION_KEYWORDS.items():
        for kw in keywords:
            if kw.lower() in text:
                scores[mid] += 1
    return scores


def classify_question_module(question: str) -> str | None:
    scores = score_modules(question)
    best = max(scores.values())
    if best <= 0:
        return None
    for mid in MODULE_IDS:
        if scores[mid] == best:
            return mid
    return None


def guard_cross_module(
    question: str,
    locked_module: str | None,
    *,
    built_modules: list[str] | None = None,
) -> dict[str, Any]:
    locked = normalize_module_id(locked_module)
    scores = score_modules(question)
    target = classify_question_module(question)
    if not locked or target is None or target == locked:
        return {
            "locked_module": locked,
            "in_scope": True,
            "target_module": target,
            "target_label": module_label(target) if target else "",
            "built": None,
            "scores": scores,
        }
    built = built_modules if built_modules is not None else []
    return {
        "locked_module": locked,
        "in_scope": False,
        "target_module": target,
        "target_label": module_label(target),
        "built": target in set(built),
        "target_tag": module_tag(target),
        "scores": scores,
    }


__all__ = [
    "LEGACY_MODULE_MAP",
    "MODULE_BY_ID",
    "MODULE_IDS",
    "MODULE_NAME_KEYWORDS",
    "MODULE_QUESTION_KEYWORDS",
    "ModuleDomain",
    "TOP_MODULES",
    "TopModuleId",
    "bundle_module_index",
    "classify_question_module",
    "guard_cross_module",
    "map_term_to_module",
    "material_module_cells",
    "module_definitions",
    "module_label",
    "module_tag",
    "normalize_module_id",
    "platform_module_matrix",
    "score_modules",
]
