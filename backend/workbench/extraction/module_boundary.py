"""Builder single-module boundary locking, `TARGET.md` generator, `G12_MODULE_BOUNDARY` gate, and stub adaptation."""

from __future__ import annotations

import copy
import json
from pathlib import Path
import re
from typing import Any

from workbench.extraction.path_safety import (
    UnsafeWorkspacePathError,
    resolve_contained_no_symlink,
    safe_write_bytes_no_symlink,
)
from workbench.meta_schema.atlas_v1 import (
    ATLAS_MODULE_BY_ID,
    module_label,
    module_tag,
    normalize_module_id,
    validate_module_id,
)
from workbench.meta_schema.models import OntologyBundle

# Strong negative-boundary generic cues per target module (detects unmistakable cross-module drift).
_BOUNDARY_FORBIDDEN_CUES: dict[str, tuple[tuple[str, str, tuple[str, ...]], ...]] = {
    "M2": (
        (
            "M6",
            "工具与手段（表征仪器/软件模型）",
            (
                "表征仪器", "xrd", "sem", "tem", "ebsd", "xps", "扫描电镜", "透射电镜",
                "衍射仪", "光谱仪", "显微镜", "试验机", "传感器", "检测设备", "分析仪", "测试系统",
                "instrument", "diffractometer", "spectrometer", "microscope", "analyzer",
                "characterizationmethod", "softwareversion", "modelartifact",
            ),
        ),
        (
            "M7",
            "认知活动（表征/检测/试验执行）",
            (
                "表征活动", "表征执行", "表征过程", "检测活动", "检验活动", "试验执行", "测量过程",
                "取样执行", "制样执行", "电镜观察", "认知活动",
                "characterisationexecution", "characterizationexecution", "inspectionexecution",
                "measurementprocess", "samplingexecution", "mechanicaltestexecution",
                "interfaciallayerinspection",
            ),
        ),
        (
            "M8",
            "观测数据（数据集/原始谱图/判定记录）",
            (
                "观测数据", "数据集", "原始数据", "处理后数据", "谱图数据", "测量结果", "检测结果",
                "检测报告", "检验证书", "合格判定", "不合格判定", "质量评价", "证据片段", "来源文档",
                "measurementdataset", "rawdata", "processeddata", "dataset", "quantityvalue",
                "evidencefragment", "qualityassessment", "inspectiondocument",
            ),
        ),
        (
            "M5",
            "服役表现（终端服役工况与失效）",
            (
                "服役表现", "服役失效", "在役衰减", "服役寿命", "蠕变失效", "疲劳失效", "长期服役",
                "servicefailure", "serviceperformance", "fieldfailure", "creepfailure",
            ),
        ),
    ),
    "M1": (
        ("M2", "制备与工艺", ("工艺步骤", "制备执行", "热处理执行", "工艺执行", "manufacturingprocess", "heattreatmentexecution")),
        ("M6", "工具与手段", ("衍射仪", "光谱仪", "扫描电镜", "instrument", "spectrometer", "diffractometer")),
        ("M7", "认知活动", ("表征执行", "检测活动", "测量过程", "characterizationexecution", "measurementprocess")),
        ("M8", "观测数据", ("观测数据集", "原始谱图", "measurementdataset", "rawdata", "evidencefragment")),
    ),
    "M3": (
        ("M2", "制备与工艺", ("工艺步骤", "制备执行", "热处理执行", "heattreatmentexecution", "manufacturingprocess")),
        ("M6", "工具与手段", ("衍射仪", "光谱仪", "扫描电镜", "diffractometer", "spectrometer", "instrument")),
        ("M7", "认知活动", ("表征执行", "检测活动", "测量过程", "characterizationexecution", "measurementprocess")),
        ("M8", "观测数据", ("观测数据集", "原始谱图", "measurementdataset", "rawdata", "evidencefragment")),
    ),
    "M4": (
        ("M5", "服役表现", ("服役失效", "在役衰减", "服役寿命", "servicefailure", "fieldfailure")),
        ("M6", "工具与手段", ("衍射仪", "光谱仪", "试验机", "diffractometer", "spectrometer", "instrument")),
        ("M7", "认知活动", ("表征执行", "检测活动", "试验执行", "characterizationexecution", "measurementprocess")),
        ("M8", "观测数据", ("观测数据集", "measurementdataset", "rawdata", "evidencefragment")),
    ),
    "M5": (
        ("M2", "制备与工艺", ("工艺步骤", "制备执行", "热处理执行", "heattreatmentexecution")),
        ("M6", "工具与手段", ("衍射仪", "光谱仪", "diffractometer", "spectrometer", "instrument")),
        ("M8", "观测数据", ("观测数据集", "measurementdataset", "rawdata", "evidencefragment")),
    ),
    "M6": (
        ("M2", "制备与工艺", ("工艺步骤", "制备执行", "热处理执行", "heattreatmentexecution")),
        ("M7", "认知活动", ("表征执行", "取样执行", "制样执行", "measurementprocess", "characterizationexecution")),
        ("M8", "观测数据", ("观测数据集", "rawdata", "measurementdataset", "evidencefragment")),
    ),
    "M7": (
        ("M2", "制备与工艺", ("工艺步骤", "制备执行", "热处理执行", "heattreatmentexecution")),
        ("M6", "工具与手段", ("衍射仪", "光谱仪", "电子显微镜", "diffractometer", "spectrometer")),
        ("M8", "观测数据", ("观测数据集", "rawdata", "measurementdataset", "evidencefragment")),
    ),
    "M8": (
        ("M2", "制备与工艺", ("工艺步骤", "制备执行", "热处理执行", "heattreatmentexecution")),
        ("M6", "工具与手段", ("衍射仪", "光谱仪", "diffractometer", "spectrometer", "instrument")),
    ),
}


def format_module_session_title(
    domain_name: str,
    mode: str,
    target_module_id: str | None = None,
) -> str:
    """Format default Builder session title including `[M_i 模块名]` when module-locked."""
    mid = validate_module_id(target_module_id)
    base_domain = (domain_name or "").strip() or ("新领域" if mode == "cold_start" else "领域")
    suffix = "冷启动建模" if mode == "cold_start" else "增量建模"
    if mid:
        return f"{module_tag(mid)} {base_domain} {suffix}"
    return f"{base_domain} {suffix}"


def format_locked_topic_title(
    domain_name: str,
    topic_summary: str,
    target_module_id: str | None = None,
) -> str:
    """Format topic-based default title after first message, preserving `[M_i 模块名]` prefix."""
    mid = validate_module_id(target_module_id)
    short_topic = (topic_summary or "").strip()[:24]
    if mid:
        return f"{module_tag(mid)} {domain_name}：{short_topic}"
    return f"{domain_name}：{short_topic}"


def render_builder_target_markdown(
    *,
    mode: str,
    domain_id: str,
    domain_name: str,
    baseline_version: str,
    target_module_id: str,
) -> str:
    """Render `TARGET.md` staged into the Builder sandbox when `target_module_id` is locked."""
    mid = validate_module_id(target_module_id)
    if not mid:
        return ""
    mod = ATLAS_MODULE_BY_ID[mid]
    row_label = "客观本体域 (C-PSPP)" if mod["domain"] == "ontic" else "认知观测域"
    anchors_lines = "\n".join(f"- `{a}`" for a in mod["standard_anchors"])
    forbidden_groups = _BOUNDARY_FORBIDDEN_CUES.get(mid, ())
    forbidden_lines = "\n".join(
        f"- 严禁混入 **`{other_mid} {label}`**（典型禁用词例：{', '.join(cues[:6])}）"
        for other_mid, label, cues in forbidden_groups
    ) or "- 严格围绕本模块核心语义建类，避免跨模块冗余。"

    mode_label = "冷启动新建 V0.1" if mode == "cold_start" else f"基线增量演进（基线 {baseline_version}）"
    return "\n".join(
        [
            f"# 建本体单模块锁定契约：{module_tag(mid)}",
            "",
            f"- **目标材料/领域**：{domain_name or domain_id} (`{domain_id}`)",
            f"- **建模坐标键**：`({domain_id}, {mid})` — {mode_label}",
            f"- **顶层域归属**：{row_label}",
            f"- **模块英文定位**：`{mod['en']}`",
            f"- **本模块核心范围**：{mod['boundary_summary']}",
            "",
            "## 1. 顶层标准复用锚点（Ontology Atlas V1.0）",
            anchors_lines,
            "",
            "## 2. 本行业留白待自建内容",
            f"- {mod['blank_summary']}",
            "",
            "## 3. 负边界红线（`G12_MODULE_BOUNDARY` 确定性门禁拦截）",
            f"- {mod['negative_boundary']}",
            forbidden_lines,
            "",
            "## 4. `draft.json` 填写要求",
            f"- 新增词项的 `module` 字段请统一填写：`{mid} {mod['name']}`",
            "- 运行 `python3 extraction_cli.py validate` 时会自动执行 `G12_MODULE_BOUNDARY` 跨模块混入检测；如命中其他模块负边界词项，请移除或留待对应目标模块独立会话建模。",
            "",
        ]
    )


def write_builder_target_file(
    session_dir: Path,
    *,
    mode: str,
    domain_id: str,
    domain_name: str,
    baseline_version: str,
    target_module_id: str,
) -> None:
    """Write or update `TARGET.md` inside Builder `session_dir` when `target_module_id` is locked."""
    mid = validate_module_id(target_module_id)
    if not mid:
        return
    content = render_builder_target_markdown(
        mode=mode,
        domain_id=domain_id,
        domain_name=domain_name,
        baseline_version=baseline_version,
        target_module_id=mid,
    )
    safe_write_bytes_no_symlink(session_dir, "TARGET.md", content.encode("utf-8"))


def check_g12_module_boundary(
    additions: dict[str, Any],
    target_module_id: str | None,
) -> tuple[list[str], list[str]]:
    """Deterministic `G12_MODULE_BOUNDARY` gate checking extracted additions against negative boundary.

    Returns `(errors, warnings)`. Never blocks legacy unlocked sessions (`target_module_id == ""`).
    """
    mid = normalize_module_id(target_module_id)
    if not mid:
        return [], []
    forbidden_groups = _BOUNDARY_FORBIDDEN_CUES.get(mid, ())
    if not forbidden_groups:
        return [], []

    errors: list[str] = []
    warnings: list[str] = []
    cur_label = f"{mid} {module_label(mid)}"

    for grp in ("entity_types", "relation_types", "properties", "parameter_catalog"):
        for item in additions.get(grp) or []:
            if not isinstance(item, dict):
                continue
            code = str(item.get("code") or "").strip()
            name = str(item.get("name") or "").strip()
            mod_raw = str(item.get("module") or "").strip()
            if not code and not name:
                continue

            # Explicit mismatch on `module` field (e.g. "M6 工具与手段" while locked to "M2")
            declared_mid = normalize_module_id(mod_raw)
            if declared_mid and declared_mid != mid:
                errors.append(
                    f"[G12_MODULE_BOUNDARY] ({code or name}) 当前会话锁定「{cur_label}」，"
                    f"但词项「{name or code}」声明归属「{declared_mid} {module_label(declared_mid)}」；请移除或改至目标模块独立会话建模。"
                )
                continue

            # Strong keyword/name/code negative-boundary check
            hay_code = code.lower()
            hay_name = name.lower()
            hay_mod = mod_raw.lower()
            matched_violation: tuple[str, str, str] | None = None
            for other_mid, other_label, cues in forbidden_groups:
                for cue in cues:
                    cue_low = cue.lower()
                    if cue_low in hay_name or cue_low in hay_code:
                        # Avoid short ASCII false-positive substrings (e.g. "sem" in "assembly")
                        if cue_low.isascii() and len(cue_low) <= 4:
                            if not re.search(rf"(?:^|[^a-z]){re.escape(cue_low)}(?:$|[^a-z])", f"{hay_code} {hay_name}"):
                                continue
                        matched_violation = (other_mid, other_label, cue)
                        break
                if matched_violation:
                    break

            if matched_violation:
                other_mid, other_label, cue = matched_violation
                errors.append(
                    f"[G12_MODULE_BOUNDARY] ({code or name}) 词项「{name or code}」命中负边界词「{cue}」，"
                    f"疑似属于「{other_mid} {other_label}」，不得混入当前锁定模块「{cur_label}」。"
                )
            elif mid == "M2" and any(k in hay_mod for k in ("表征", "检测", "仪器", "观测数据", "服役")):
                warnings.append(
                    f"[G12_MODULE_BOUNDARY] ({code or name}) 词项「{name or code}」的 module 字段「{mod_raw}」疑似跨出「{cur_label}」，建议核实并改为「{cur_label}」。"
                )

    return errors, warnings


def inject_target_module_into_ontology_json(
    ontology_path: Path,
    target_module_id: str | None,
) -> None:
    """Persist `metadata.target_module_id` into a compiled `studio_bundle/ontology.json`."""
    mid = validate_module_id(target_module_id)
    if not mid or not ontology_path.is_file():
        return
    try:
        payload = json.loads(ontology_path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return
    if not isinstance(payload, dict):
        return
    meta = payload.get("metadata") if isinstance(payload.get("metadata"), dict) else {}
    meta["target_module_id"] = mid
    meta["target_module_name"] = module_label(mid)
    payload["metadata"] = meta
    ontology_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def inject_target_module_in_studio_dirs(
    auth_vault: Path,
    ws_real: Path,
    out_rel: str,
    target_module_id: str | None,
) -> None:
    """Persist `metadata.target_module_id` into both vault and mirrored workspace `ontology.json`."""
    mid = validate_module_id(target_module_id)
    if not mid:
        return
    try:
        vault_ont = resolve_contained_no_symlink(
            auth_vault, f"{out_rel}/ontology.json", must_exist=False
        )
        inject_target_module_into_ontology_json(vault_ont, mid)
        if auth_vault != ws_real:
            ws_ont = resolve_contained_no_symlink(
                ws_real, "studio_bundle/ontology.json", must_exist=False
            )
            inject_target_module_into_ontology_json(ws_ont, mid)
    except UnsafeWorkspacePathError:
        return


def adapt_stub_draft_for_target_module(
    stub_draft: dict[str, Any],
    *,
    target_module_id: str | None,
    baseline_bundle: OntologyBundle,
    source_id: str,
    quotes: list[str],
    suffix: str,
) -> dict[str, Any]:
    """Ensure offline stub Builder drafts strictly conform to `target_module_id` and pass `G12_MODULE_BOUNDARY`."""
    mid = normalize_module_id(target_module_id)
    if not mid:
        return stub_draft

    adapted = copy.deepcopy(stub_draft)
    additions = adapted.setdefault("additions", {})
    tag = re.sub(r"[^A-Za-z0-9]", "", suffix)[:6].capitalize() or "A1"
    mod_tag = f"{mid} {module_label(mid)}"
    q0 = quotes[0] if quotes else "Controlled thermal conditioning stage."

    if mid == "M2":
        # Replace any default M7 inspection entity with an M2 process stage while preserving parent depth & relation count.
        orig_ents = list(additions.get("entity_types") or [])
        removed_ents = [
            e
            for e in orig_ents
            if "inspection" in str(e.get("code") or "").lower()
            or "表征" in str(e.get("name") or "")
        ]
        kept_ents = [e for e in orig_ents if e not in removed_ents]
        for e in kept_ents:
            if e.get("code") != "ManufacturingActivityRoot":
                e["module"] = mod_tag
        parent_code = (
            removed_ents[0].get("parent")
            if removed_ents and removed_ents[0].get("parent")
            else (
                kept_ents[0]["code"]
                if kept_ents
                else (baseline_bundle.entity_types[0].code if baseline_bundle.entity_types else None)
            )
        )
        extra_code = f"HoldingTemperatureRamp{tag}"
        kept_ents.append(
            {
                "code": extra_code,
                "name": f"升温保温控制段{tag}",
                "definition": "在受控热加工或制备工序中按设定升温速率与保温窗口执行的工艺阶段。",
                "parent": parent_code,
                "module": mod_tag,
            }
        )
        additions["entity_types"] = kept_ents
        valid_codes = {e["code"] for e in kept_ents}
        kept_rels: list[dict[str, Any]] = []
        removed_rel = False
        for r in additions.get("relation_types") or []:
            if "evaluates" in str(r.get("code") or "").lower():
                removed_rel = True
                continue
            r["module"] = mod_tag
            kept_rels.append(r)
        rel_code = f"precedesProcessStep{tag}"
        rel_source = next(
            (str(e["code"]) for e in kept_ents if str(e.get("code")) != extra_code and str(e.get("code")) != "ManufacturingActivityRoot"),
            parent_code or extra_code,
        )
        if removed_rel:
            kept_rels.append(
                {
                    "code": rel_code,
                    "name": "衔接后续控制段",
                    "definition": "表示前序制备工艺阶段完成后衔接进入下一受控升温保温工艺段。",
                    "source": [rel_source],
                    "target": [extra_code],
                    "module": mod_tag,
                }
            )
        additions["relation_types"] = kept_rels
        for grp in ("properties", "parameter_catalog"):
            for it in additions.get(grp) or []:
                it["module"] = mod_tag
                if grp == "properties":
                    it["owners"] = [
                        ow for ow in (it.get("owners") or []) if ow in valid_codes
                    ] or [kept_ents[-1]["code"]]
        valid_all = valid_codes | {
            str(it.get("code"))
            for grp in ("relation_types", "properties", "parameter_catalog")
            for it in (additions.get(grp) or [])
            if it.get("code")
        }
        evs = [
            ev
            for ev in (adapted.get("evidence") or [])
            if str(ev.get("code") or "") in valid_all
        ]
        evs.append(
            {
                "code": extra_code,
                "source_id": source_id,
                "quote": q0,
                "modeling_reason": f"按锁定模块「{mod_tag}」补充受控升温保温工艺段",
            }
        )
        if removed_rel:
            evs.append(
                {
                    "code": rel_code,
                    "source_id": source_id,
                    "quote": q0,
                    "modeling_reason": f"按锁定模块「{mod_tag}」补充工序阶段衔接关系",
                }
            )
        adapted["evidence"] = evs
        return adapted

    # For other locked modules, tag all non-root additions cleanly to `mod_tag`
    for grp in ("entity_types", "relation_types", "properties", "parameter_catalog"):
        for it in additions.get(grp) or []:
            if it.get("code") != "ManufacturingActivityRoot":
                it["module"] = mod_tag
    return adapted


__all__ = [
    "adapt_stub_draft_for_target_module",
    "check_g12_module_boundary",
    "format_locked_topic_title",
    "format_module_session_title",
    "inject_target_module_in_studio_dirs",
    "inject_target_module_into_ontology_json",
    "render_builder_target_markdown",
    "write_builder_target_file",
]
