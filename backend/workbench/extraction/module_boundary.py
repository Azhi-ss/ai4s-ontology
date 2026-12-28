"""Builder multi-module target contract (`1..8` partitions), `TARGET.md` generator, `G12_MODULE_BOUNDARY` gate, and stub adaptation."""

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
    ATLAS_MODULE_IDS,
    module_label,
    module_tag,
    normalize_module_id,
    normalize_module_ids,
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


def format_module_ids_tag(
    target_module_ids: list[str] | str | None = None,
    target_module_id: str | None = None,
) -> str:
    """Format compact bracketed prefix for 1..8 selected modules."""
    mids = normalize_module_ids(target_module_ids, target_module_id)
    if not mids:
        return ""
    if len(mids) == 1:
        return module_tag(mids[0])
    if len(mids) == len(ATLAS_MODULE_IDS):
        return "[全8模块]"
    if mids == ["M1", "M2", "M3", "M4", "M5"]:
        return "[C-PSPP 5模块]"
    if mids == ["M6", "M7", "M8"]:
        return "[认知观测域 3模块]"
    if len(mids) <= 3:
        return f"[{'+'.join(module_label(m) for m in mids)}]"
    return f"[{module_label(mids[0])}+{module_label(mids[1])}等{len(mids)}模块]"


def format_module_session_title(
    domain_name: str,
    mode: str,
    target_module_id: str | None = None,
    *,
    target_module_ids: list[str] | None = None,
) -> str:
    """Format default Builder session title including selected module partition prefix."""
    tag = format_module_ids_tag(target_module_ids, target_module_id)
    base_domain = (domain_name or "").strip() or ("新领域" if mode == "cold_start" else "领域")
    suffix = "冷启动建模" if mode == "cold_start" else "增量融合"
    if tag:
        return f"{tag} {base_domain} {suffix}"
    return f"{base_domain} {suffix}"


def format_locked_topic_title(
    domain_name: str,
    topic_summary: str,
    target_module_id: str | None = None,
    *,
    target_module_ids: list[str] | None = None,
) -> str:
    """Format topic-based default title after first message, preserving selected module prefix."""
    tag = format_module_ids_tag(target_module_ids, target_module_id)
    short_topic = (topic_summary or "").strip()[:24]
    if tag:
        return f"{tag} {domain_name}：{short_topic}"
    return f"{domain_name}：{short_topic}"


def render_builder_target_markdown(
    *,
    mode: str,
    domain_id: str,
    domain_name: str,
    baseline_version: str,
    target_module_id: str = "",
    target_module_ids: list[str] | None = None,
) -> str:
    """Render `TARGET.md` staged into the Builder sandbox for 1..8 selected modules."""
    mids = normalize_module_ids(target_module_ids, target_module_id)
    if not mids:
        return ""
    allowed_set = set(mids)
    mode_label = (
        "冷启动新建材料统一大图（V0.1）"
        if mode == "cold_start"
        else f"已有材料统一大图增量融合（完整基线 {baseline_version}）"
    )
    selected_labels = "、".join(f"{m} {module_label(m)}" for m in mids)
    section_lines: list[str] = []
    for mid in mids:
        mod = ATLAS_MODULE_BY_ID[mid]
        row_label = "客观本体域 (C-PSPP)" if mod["domain"] == "ontic" else "认知观测域"
        anchors = " / ".join(f"`{a}`" for a in mod["standard_anchors"])
        section_lines.extend(
            [
                f"### {mid} {mod['name']}（`{mod['en']}` · {row_label}）",
                f"- **核心范围**：{mod['boundary_summary']}",
                f"- **顶层标准复用锚点**：{anchors}",
                f"- **领域留白自建**：{mod['blank_summary']}",
                f"- **`module` 字段规范写法**：`{mid} {mod['name']}`",
                "",
            ]
        )

    unselected_mids = [m for m in ATLAS_MODULE_IDS if m not in allowed_set]
    forbidden_lines: list[str] = []
    seen_forbidden: set[str] = set()
    for mid in mids:
        for other_mid, label, cues in _BOUNDARY_FORBIDDEN_CUES.get(mid, ()):
            if other_mid in allowed_set or other_mid in seen_forbidden:
                continue
            seen_forbidden.add(other_mid)
            forbidden_lines.append(
                f"- 严禁混入未勾选分区 **`{other_mid} {label}`**（典型禁用词例：{', '.join(cues[:6])}）"
            )
    if not unselected_mids:
        forbidden_lines = [
            "- 本会话已勾选全 8 个模块（C-PSPP + 认知观测域全开放），允许在统一材料大图中完整建模并建立跨分区关联边；每个词项请按实际语义标注准确的 `M1`..`M8` `module` 字段。"
        ]
    elif not forbidden_lines:
        forbidden_lines = ["- 严格围绕上述已勾选分区核心语义建模，避免向未勾选分区越界。"]

    fusion_lines = (
        [
            "## 2. 统一大图增量融合与 T-Box 稳定性红线（`G13_TBOX_STABILITY`）",
            f"- 当前 `baseline/ontology.json` 已装载「{domain_name or domain_id}」的完整统一大图，**严禁另起割裂新图或覆盖丢弃其他已建分区**。",
            "- **T-Box 稳定 / A-Box 持续叠加**：保持基线既有顶层核心类骨架与未勾选分区概念稳定不变，禁止删除或改写基线核心类的父类；在本次勾选分区内增量新增子类、具体工况/参数/实证词项（A-Box），并建立与既有分区的跨模块语义关联边（如 `M1 成分 → M2 工艺 → M3 结构 → M4 性能 → M5 服役` 及 `M6–M8` 观测衔接）。",
            "",
        ]
        if mode == "incremental"
        else [
            "## 2. 多分区连通建图原则（World Model）",
            f"- 为「{domain_name or domain_id}」构建同一张连通的领域本体大图：已勾选的 {len(mids)} 个模块是同一张大图的分区，鼓励建立跨分区因果与观测衔接关系，而非彼此孤立的散点。",
            "",
        ]
    )

    header_title = (
        f"# 建本体多模块统一大图契约：{format_module_ids_tag(mids)}"
        if len(mids) > 1
        else f"# 建本体模块契约：{module_tag(mids[0])}"
    )
    return "\n".join(
        [
            header_title,
            "",
            f"- **目标材料/领域**：{domain_name or domain_id} (`{domain_id}`)",
            f"- **建模模式**：{mode_label}",
            f"- **本次勾选分区（{len(mids)}/8）**：{selected_labels}",
            "",
            "## 1. 已勾选分区职责与标准锚点",
            "",
            *section_lines,
            *fusion_lines,
            "## 3. 未勾选分区负边界红线（`G12_MODULE_BOUNDARY` 确定性门禁）",
            *forbidden_lines,
            "",
            "## 4. `draft.json` 填写与校验要求",
            f"- 每个新增词项的 `module` 字段请准确填写为已勾选分区之一（如 `{module_label(mids[0])}`）；跨分区关联边可连接任意已勾选分区或基线既有核心概念。",
            "- 对用户汇报或说明分区归属时，一律直接称呼中文分区名（如「制备与工艺」「服役表现」），严禁向用户暴露内部代号 `M1`–`M8`。",
            "- 运行 `python3 extraction_cli.py validate` 时会自动执行 `G01–G10`、`G12_MODULE_BOUNDARY` 与 `G13_TBOX_STABILITY` 确定性门禁校验。",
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
    target_module_id: str = "",
    target_module_ids: list[str] | None = None,
) -> None:
    """Write or update `TARGET.md` inside Builder `session_dir` for 1..8 selected modules."""
    mids = normalize_module_ids(target_module_ids, target_module_id)
    if not mids:
        return
    content = render_builder_target_markdown(
        mode=mode,
        domain_id=domain_id,
        domain_name=domain_name,
        baseline_version=baseline_version,
        target_module_ids=mids,
    )
    safe_write_bytes_no_symlink(session_dir, "TARGET.md", content.encode("utf-8"))


def check_g12_module_boundary(
    additions: dict[str, Any],
    target_module_id: str | None = None,
    *,
    target_module_ids: list[str] | None = None,
) -> tuple[list[str], list[str]]:
    """Deterministic `G12_MODULE_BOUNDARY` gate checking extracted additions against UNSELECTED modules.

    Returns `(errors, warnings)`. Never blocks unlocked sessions or full 8-module World Model sessions.
    Allows cross-module relations connecting any selected modules (or existing baseline anchors).
    """
    mids = normalize_module_ids(target_module_ids, target_module_id)
    if not mids or len(mids) >= len(ATLAS_MODULE_IDS):
        return [], []
    allowed_set = set(mids)
    cur_label = "、".join(f"{m} {module_label(m)}" for m in mids)

    # Build combined negative cues strictly for UNSELECTED modules
    unselected_cues: list[tuple[str, str, tuple[str, ...]]] = []
    seen_other: set[str] = set()
    for mid in mids:
        for other_mid, other_label, cues in _BOUNDARY_FORBIDDEN_CUES.get(mid, ()):
            if other_mid in allowed_set or other_mid in seen_other:
                continue
            seen_other.add(other_mid)
            unselected_cues.append((other_mid, other_label, cues))

    errors: list[str] = []
    warnings: list[str] = []

    for grp in ("entity_types", "relation_types", "properties", "parameter_catalog"):
        for item in additions.get(grp) or []:
            if not isinstance(item, dict):
                continue
            code = str(item.get("code") or "").strip()
            name = str(item.get("name") or "").strip()
            mod_raw = str(item.get("module") or "").strip()
            if not code and not name:
                continue

            declared_mid = normalize_module_id(mod_raw)
            if declared_mid and declared_mid not in allowed_set:
                errors.append(
                    f"[G12_MODULE_BOUNDARY] ({code or name}) 当前会话勾选范围「{cur_label}」，"
                    f"但词项「{name or code}」声明归属未勾选分区「{declared_mid} {module_label(declared_mid)}」；请移除或勾选对应分区后再融合。"
                )
                continue

            # Allow cross-module relations to reference cues cleanly when multiple modules are active
            if grp == "relation_types" and len(mids) >= 2:
                continue

            hay_code = code.lower()
            hay_name = name.lower()
            hay_mod = mod_raw.lower()
            matched_violation: tuple[str, str, str] | None = None
            for other_mid, other_label, cues in unselected_cues:
                for cue in cues:
                    cue_low = cue.lower()
                    if cue_low in hay_name or cue_low in hay_code:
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
                    f"疑似属于未勾选分区「{other_mid} {other_label}」，不得混入当前勾选范围「{cur_label}」。"
                )
            elif mids == ["M2"] and any(k in hay_mod for k in ("表征", "检测", "仪器", "观测数据", "服役")):
                warnings.append(
                    f"[G12_MODULE_BOUNDARY] ({code or name}) 词项「{name or code}」的 module 字段「{mod_raw}」疑似跨出「{cur_label}」，建议核实并改为「{cur_label}」。"
                )

    return errors, warnings


def inject_target_module_into_ontology_json(
    ontology_path: Path,
    target_module_id: str | None = None,
    *,
    target_module_ids: list[str] | None = None,
) -> None:
    """Persist `metadata.target_module_ids` and `metadata.target_module_id` into compiled `ontology.json`."""
    mids = normalize_module_ids(target_module_ids, target_module_id)
    if not mids or not ontology_path.is_file():
        return
    try:
        payload = json.loads(ontology_path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return
    if not isinstance(payload, dict):
        return
    meta = payload.get("metadata") if isinstance(payload.get("metadata"), dict) else {}
    meta["target_module_id"] = mids[0]
    meta["target_module_name"] = module_label(mids[0])
    meta["target_module_ids"] = mids
    meta["target_module_names"] = [module_label(m) for m in mids]
    payload["metadata"] = meta
    ontology_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def inject_target_module_in_studio_dirs(
    auth_vault: Path,
    ws_real: Path,
    out_rel: str,
    target_module_id: str | None = None,
    *,
    target_module_ids: list[str] | None = None,
) -> None:
    """Persist `metadata.target_module_ids` into both vault and mirrored workspace `ontology.json`."""
    mids = normalize_module_ids(target_module_ids, target_module_id)
    if not mids:
        return
    try:
        vault_ont = resolve_contained_no_symlink(
            auth_vault, f"{out_rel}/ontology.json", must_exist=False
        )
        inject_target_module_into_ontology_json(vault_ont, target_module_ids=mids)
        if auth_vault != ws_real:
            ws_ont = resolve_contained_no_symlink(
                ws_real, "studio_bundle/ontology.json", must_exist=False
            )
            inject_target_module_into_ontology_json(ws_ont, target_module_ids=mids)
    except UnsafeWorkspacePathError:
        return


def adapt_stub_draft_for_target_module(
    stub_draft: dict[str, Any],
    *,
    target_module_id: str | None = None,
    target_module_ids: list[str] | None = None,
    baseline_bundle: OntologyBundle,
    source_id: str,
    quotes: list[str],
    suffix: str,
) -> dict[str, Any]:
    """Ensure offline stub Builder drafts strictly conform to 1..8 selected modules and pass G12/G13."""
    mids = normalize_module_ids(target_module_ids, target_module_id)
    if not mids:
        return stub_draft

    adapted = copy.deepcopy(stub_draft)
    additions = adapted.setdefault("additions", {})
    tag = re.sub(r"[^A-Za-z0-9]", "", suffix)[:6].capitalize() or "A1"
    primary_mid = mids[0]
    mod_tag = f"{primary_mid} {module_label(primary_mid)}"
    q0 = quotes[0] if quotes else "Controlled thermal conditioning stage."

    if mids == ["M2"]:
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

    # For single non-M2 or multi-module (2..8) targets, assign valid selected modules and avoid unselected-module cues
    allowed_set = set(mids)
    ents = list(additions.get("entity_types") or [])
    non_root_ents = [e for e in ents if e.get("code") != "ManufacturingActivityRoot"]
    for idx, ent in enumerate(non_root_ents):
        chosen_mid = mids[idx % len(mids)]
        ent["module"] = f"{chosen_mid} {module_label(chosen_mid)}"
        if "M7" not in allowed_set and (
            "inspection" in str(ent.get("code") or "").lower() or "表征" in str(ent.get("name") or "")
        ):
            old_code = str(ent["code"])
            new_code = f"PartitionConcept{chosen_mid}{tag}"
            ent["code"] = new_code
            ent["name"] = f"{module_label(chosen_mid)}核心概念{tag}"
            ent["definition"] = f"归属于「{chosen_mid} {module_label(chosen_mid)}」分区的领域核心概念。"
            for r in additions.get("relation_types") or []:
                r["source"] = [new_code if s == old_code else s for s in (r.get("source") or [])]
                r["target"] = [new_code if t == old_code else t for t in (r.get("target") or [])]
            for p in additions.get("properties") or []:
                p["owners"] = [new_code if o == old_code else o for o in (p.get("owners") or [])]
            for ev in adapted.get("evidence") or []:
                if ev.get("code") == old_code:
                    ev["code"] = new_code

    for grp in ("relation_types", "properties", "parameter_catalog"):
        for idx, it in enumerate(additions.get(grp) or []):
            if it.get("code") != "ManufacturingActivityRoot":
                chosen_mid = mids[idx % len(mids)]
                it["module"] = f"{chosen_mid} {module_label(chosen_mid)}"
    return adapted


__all__ = [
    "adapt_stub_draft_for_target_module",
    "check_g12_module_boundary",
    "format_locked_topic_title",
    "format_module_ids_tag",
    "format_module_session_title",
    "inject_target_module_in_studio_dirs",
    "inject_target_module_into_ontology_json",
    "render_builder_target_markdown",
    "write_builder_target_file",
]
