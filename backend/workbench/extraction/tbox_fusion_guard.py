"""Deterministic T-Box stability & unselected-partition guard (`G13_TBOX_STABILITY`) for unified incremental fusion."""

from __future__ import annotations

from typing import Any

from workbench.meta_schema.atlas_v1 import (
    classify_bundle_atlas_modules,
    module_label,
    normalize_module_ids,
)
from workbench.meta_schema.models import OntologyBundle


def _as_dict(item: Any) -> dict[str, Any] | None:
    if isinstance(item, dict):
        return item
    if hasattr(item, "model_dump"):
        dumped = item.model_dump(mode="json")
        return dumped if isinstance(dumped, dict) else None
    return None


def _extract_codes(items: Any) -> list[str]:
    out: list[str] = []
    for raw in items or []:
        if isinstance(raw, str):
            code = raw.strip()
        elif isinstance(raw, dict):
            code = str(raw.get("code") or "").strip()
        else:
            code = str(getattr(raw, "code", "") or "").strip()
        if code:
            out.append(code)
    return out


def _norm_opt_str(val: Any) -> str | None:
    s = str(val or "").strip()
    return s or None


def _norm_str_list(val: Any) -> list[str]:
    if not isinstance(val, (list, tuple, set)):
        return []
    return sorted({str(x).strip() for x in val if str(x).strip()})


def _identify_tbox_core_codes(baseline_bundle: OntologyBundle) -> set[str]:
    """Identify stable upper T-Box skeleton codes (root classes and non-leaf parent classes)."""
    active_ents = [
        e for e in baseline_bundle.entity_types if e.lifecycle_status != "deprecated"
    ]
    active_codes = {e.code for e in active_ents}
    parent_codes = {
        str(e.parent)
        for e in active_ents
        if e.parent and str(e.parent) in active_codes
    }
    root_codes = {
        e.code
        for e in active_ents
        if not e.parent or str(e.parent) not in active_codes
    }
    return root_codes | parent_codes


def check_g13_tbox_fusion_stability(
    *,
    baseline_bundle: OntologyBundle,
    additions: dict[str, Any],
    deprecate_codes: list[Any] | None = None,
    explicit_deletes: list[Any] | None = None,
    target_module_ids: list[str] | str | None = None,
    target_module_id: str | None = None,
    major_rebuild: bool = False,
) -> tuple[list[str], list[str]]:
    """Protect baseline T-Box upper skeleton and unselected partitions across all 4 ontology groups.

    Covers `entity_types`, `relation_types`, `properties`, and `parameter_catalog`:
    - Blocks deleting or deprecating baseline T-Box core classes (roots / classes with children).
    - Blocks deleting, deprecating, or mutating existing baseline items in unselected partitions
      (definition / name / parent / relation endpoints / applies_to / value_type / unit).
    - Blocks re-parenting baseline T-Box core classes.
    - Allows adding subclasses under baseline T-Box classes, adding properties/parameters/evidence
      in selected partitions, unchanged closure re-references, and adding cross-module relations
      linking selected partitions to baseline anchor classes.
    - Skipped only when `major_rebuild=True` is explicitly set for a SemVer major-version rebuild.
    """
    if major_rebuild:
        return [], []
    active_ents = {
        e.code: e for e in baseline_bundle.entity_types if e.lifecycle_status != "deprecated"
    }
    active_rels = {
        r.code: r for r in baseline_bundle.relation_types if r.lifecycle_status != "deprecated"
    }
    active_props = {
        p.code: p for p in baseline_bundle.properties if p.lifecycle_status != "deprecated"
    }
    active_params = {
        p.code: p for p in baseline_bundle.parameter_catalog if p.lifecycle_status != "deprecated"
    }
    all_active_codes = set(active_ents) | set(active_rels) | set(active_props) | set(active_params)
    if not all_active_codes:
        return [], []

    allowed_mids = set(normalize_module_ids(target_module_ids, target_module_id))
    core_tbox = _identify_tbox_core_codes(baseline_bundle)
    _asgn, baseline_primary, _counts = classify_bundle_atlas_modules(baseline_bundle)

    errors: list[str] = []
    warnings: list[str] = []

    def _is_unselected(code: str) -> str | None:
        if not allowed_mids:
            return None
        mid = baseline_primary.get(code)
        if mid and mid not in allowed_mids:
            return mid
        return None

    # 1. Check deprecations & explicit deletions across all 4 groups
    removed_codes = _extract_codes(deprecate_codes) + _extract_codes(explicit_deletes)
    seen_removed: set[str] = set()
    for code in removed_codes:
        if code in seen_removed:
            continue
        seen_removed.add(code)
        if code in core_tbox:
            errors.append(
                f"[G13_TBOX_STABILITY] ({code}) 增量融合模式下禁止删除或废弃既有统一大图的顶层 T-Box 核心骨架类 `{code}`，请保持 T-Box 稳定并仅向下增量扩充子类或 A-Box 词项。"
            )
            continue
        other_mid = _is_unselected(code)
        if other_mid and code in all_active_codes:
            errors.append(
                f"[G13_TBOX_STABILITY] ({code}) 词项 `{code}` 属于未勾选的既有分区「{other_mid} {module_label(other_mid)}」，增量融合时不得删除或废弃其他分区的既有概念、关系、属性或参数。"
            )

    # 2. Check entity_types upserts
    for raw in additions.get("entity_types") or []:
        item = _as_dict(raw)
        if not item:
            continue
        code = str(item.get("code") or "").strip()
        if not code or code not in active_ents:
            continue
        base_ent = active_ents[code]
        old_parent = _norm_opt_str(base_ent.parent)
        new_parent = _norm_opt_str(item.get("parent")) if "parent" in item else old_parent
        if code in core_tbox and old_parent != new_parent:
            errors.append(
                f"[G13_TBOX_STABILITY] ({code}) 既有核心 T-Box 类 `{code}` 的父类不可在增量融合中被改写（原父类 `{old_parent}` -> `{new_parent}`），请新增下位子类挂接而非改写核心骨架。"
            )
            continue
        other_mid = _is_unselected(code)
        if other_mid:
            changed_fields: list[str] = []
            if old_parent != new_parent:
                changed_fields.append(f"parent({old_parent}->{new_parent})")
            new_def = _norm_opt_str(item.get("definition"))
            old_def = _norm_opt_str(base_ent.definition)
            if new_def and old_def and new_def != old_def:
                changed_fields.append("definition")
            new_name = _norm_opt_str(item.get("name"))
            old_name = _norm_opt_str(base_ent.name)
            if new_name and old_name and new_name != old_name:
                changed_fields.append("name")
            if changed_fields:
                errors.append(
                    f"[G13_TBOX_STABILITY] ({code}) 实体 `{code}` 归属未勾选分区「{other_mid} {module_label(other_mid)}」，增量融合时不得篡改其既有定义/父类（改动字段：{', '.join(changed_fields)}）。"
                )

    # 3. Check relation_types upserts (new cross-module relations are NOT in active_rels -> allowed!)
    for raw in additions.get("relation_types") or []:
        item = _as_dict(raw)
        if not item:
            continue
        code = str(item.get("code") or "").strip()
        if not code or code not in active_rels:
            continue
        other_mid = _is_unselected(code)
        if not other_mid:
            continue
        base_rel = active_rels[code]
        changed_fields = []
        if "source" in item and _norm_str_list(item.get("source")) != _norm_str_list(base_rel.source):
            changed_fields.append("source")
        if "target" in item and _norm_str_list(item.get("target")) != _norm_str_list(base_rel.target):
            changed_fields.append("target")
        new_def = _norm_opt_str(item.get("definition"))
        old_def = _norm_opt_str(base_rel.definition)
        if new_def and old_def and new_def != old_def:
            changed_fields.append("definition")
        new_name = _norm_opt_str(item.get("name"))
        old_name = _norm_opt_str(base_rel.name)
        if new_name and old_name and new_name != old_name:
            changed_fields.append("name")
        if changed_fields:
            errors.append(
                f"[G13_TBOX_STABILITY] ({code}) 关系 `{code}` 归属未勾选分区「{other_mid} {module_label(other_mid)}」，增量融合时不得篡改其既有端点或定义（改动字段：{', '.join(changed_fields)}）；如需跨分区连接请新增跨模块关系。"
            )

    # 4. Check properties upserts
    for raw in additions.get("properties") or []:
        item = _as_dict(raw)
        if not item:
            continue
        code = str(item.get("code") or "").strip()
        if not code or code not in active_props:
            continue
        other_mid = _is_unselected(code)
        if not other_mid:
            continue
        base_prop = active_props[code]
        changed_fields = []
        raw_owners = item.get("owners") if "owners" in item else item.get("applies_to")
        if ("owners" in item or "applies_to" in item) and _norm_str_list(raw_owners) != _norm_str_list(base_prop.owners):
            changed_fields.append("owners")
        new_def = _norm_opt_str(item.get("definition"))
        old_def = _norm_opt_str(base_prop.definition)
        if new_def and old_def and new_def != old_def:
            changed_fields.append("definition")
        new_name = _norm_opt_str(item.get("name"))
        old_name = _norm_opt_str(base_prop.name)
        if new_name and old_name and new_name != old_name:
            changed_fields.append("name")
        new_dt = _norm_opt_str(item.get("datatype") if "datatype" in item else item.get("value_type"))
        old_dt = _norm_opt_str(base_prop.datatype)
        if new_dt and old_dt and new_dt != old_dt:
            changed_fields.append("datatype")
        if changed_fields:
            errors.append(
                f"[G13_TBOX_STABILITY] ({code}) 属性 `{code}` 归属未勾选分区「{other_mid} {module_label(other_mid)}」，增量融合时不得篡改其既有定义或宿主类（改动字段：{', '.join(changed_fields)}）。"
            )

    # 5. Check parameter_catalog upserts
    for raw in additions.get("parameter_catalog") or []:
        item = _as_dict(raw)
        if not item:
            continue
        code = str(item.get("code") or "").strip()
        if not code or code not in active_params:
            continue
        other_mid = _is_unselected(code)
        if not other_mid:
            continue
        base_param = active_params[code]
        changed_fields = []
        raw_owners = item.get("owners") if "owners" in item else item.get("applies_to")
        if ("owners" in item or "applies_to" in item) and _norm_str_list(raw_owners) != _norm_str_list(base_param.owners):
            changed_fields.append("owners")
        new_def = _norm_opt_str(item.get("definition"))
        old_def = _norm_opt_str(base_param.definition)
        if new_def and old_def and new_def != old_def:
            changed_fields.append("definition")
        new_name = _norm_opt_str(item.get("name"))
        old_name = _norm_opt_str(base_param.name)
        if new_name and old_name and new_name != old_name:
            changed_fields.append("name")
        if "units" in item or "unit" in item:
            raw_units = item.get("units") if "units" in item else ([item.get("unit")] if item.get("unit") else [])
            if _norm_str_list(raw_units) != _norm_str_list(base_param.units):
                changed_fields.append("units")
        if changed_fields:
            errors.append(
                f"[G13_TBOX_STABILITY] ({code}) 参数 `{code}` 归属未勾选分区「{other_mid} {module_label(other_mid)}」，增量融合时不得篡改其既有定义、宿主类或单位（改动字段：{', '.join(changed_fields)}）。"
            )

    return errors, warnings


__all__ = ["check_g13_tbox_fusion_stability"]
