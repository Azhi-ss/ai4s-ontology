"""QA material-wide unified prompt rules, module metadata helpers, and panorama catalog layer renderer (OW-34)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from workbench.meta_schema.atlas_v1 import (
    ATLAS_MODULES,
    ATLAS_MODULE_IDS,
    module_label,
    normalize_module_id,
)
from workbench.qa_engine.graph_loader import load_panorama_coverage_readonly

_MODULE_PLAIN_FOCUS: dict[str, str] = {
    "M1": "侧重材料化学成分、原料配比与牌号配方",
    "M2": "侧重制备路线、烧结/热处理温区曲线、装备与工艺参数",
    "M3": "侧重晶体结构、相组成与多尺度显微组织",
    "M4": "侧重力学、电化学与热学等本征性能指标",
    "M5": "侧重长期服役、老化衰减、腐蚀与失效规律",
    "M6": "侧重检测仪器、表征设备、传感器与分析模型",
    "M7": "侧重取样制样、表征测试流程与实验步骤",
    "M8": "侧重原始谱图、检验报告与验收合格判据",
}

BANNED_BOUNDARY_JARGON: tuple[str, ...] = (
    "本会话锁定的是",
    "当前锁定范围",
    "锁定范围",
    "锁定模块",
    "越界代答",
    "表征执行事件",
    "被观测的制备工艺动作",
    "客观本体域",
    "认知观测域",
    "职责边界",
    "Ontic",
    "Epistemic",
)


def extract_primary_locked_module(scopes: list[dict[str, Any]]) -> dict[str, str] | None:
    """Return first legacy module scope dict `{domain_id, display_name, version, module_id, module_name}` or None."""
    for sc in scopes or []:
        if not isinstance(sc, dict):
            continue
        mid = normalize_module_id(sc.get("module_id"))
        did = str(sc.get("domain_id") or "").strip()
        if did and mid:
            return {
                "domain_id": did,
                "display_name": str(sc.get("display_name") or sc.get("domain_name") or did).strip(),
                "version": str(sc.get("version") or "").strip(),
                "module_id": mid,
                "module_name": module_label(mid),
            }
    return None


def build_module_lock_prompt_rules(
    scopes: list[dict[str, Any]],
    *,
    web_search_enabled: bool = True,
) -> str:
    """Generate concise material-wide unified World Model rule (OW-34: zero same-material refusal)."""
    _ = web_search_enabled
    dnames = [
        str(sc.get("display_name") or sc.get("domain_name") or sc.get("domain_id") or "").strip()
        for sc in (scopes or [])
        if isinstance(sc, dict) and str(sc.get("domain_id") or "").strip()
    ]
    mat_label = "、".join(dict.fromkeys(dnames)) or "当前材料"
    return (
        f"- 同材料全域贯通（{mat_label}）：该材料下八大分区与全部入库馆藏文献已全域打通，严禁按模块拒答、要求切换模块或输出 `qa-module-redirect`；直接检索本材料全部馆藏文献连贯作答，提及分区时使用中文名称且勿输出 `M1`–`M8` 内部代号。\n"
    )


def detect_out_of_module_redirect(
    data_dir: Path,
    scopes: list[dict[str, Any]],
    question: str,
) -> dict[str, Any] | None:
    """OW-34: Same-material QA is unified across all M1–M8 partitions; never intercept or force redirects."""
    _ = (data_dir, scopes, question)
    return None


def format_module_redirect_markdown(redirect: dict[str, Any]) -> str:
    """Legacy redirect formatter retained for historical renderer/unit-test compatibility."""
    dname = redirect["domain_name"]
    cur_id = redirect["current_module_id"]
    cur_name = redirect["current_module_name"]
    tgt_id = redirect["target_module_id"]
    tgt_name = redirect["target_module_name"]
    status = redirect["target_status"]
    cnt = int(redirect.get("target_term_count") or 0)
    ver = str(redirect.get("target_version") or "").strip()
    cur_focus = _MODULE_PLAIN_FOCUS.get(cur_id, "当前专题内容")

    if status == "mounted":
        ver_note = f"（版本 {ver}，已收录 {cnt} 项词条）" if ver else f"（已收录 {cnt} 项词条）"
        status_line = (
            f"当前打开的是「{dname} · {cur_name}」知识库（{cur_focus}），未收录该问题的完整内容；"
            f"相关细节收录在「{dname} · {tgt_name}」知识库{ver_note}，可点击下方建议条一键切换查看。"
        )
    else:
        status_line = (
            f"当前打开的是「{dname} · {cur_name}」知识库（{cur_focus}），未收录该问题的完整内容；"
            f"「{dname} · {tgt_name}」知识库目前尚未建立，可点击下方建议条前往新建。"
        )

    payload_json = json.dumps(redirect, ensure_ascii=False, indent=2)
    return (
        f"{redirect['reason']}\n\n"
        f"{status_line}\n\n"
        f"```qa-module-redirect\n{payload_json}\n```"
    )


def render_panorama_overview_catalog_layer(data_dir: Path, scopes: list[dict[str, Any]]) -> list[str]:
    """Render Layer 1 of `CATALOG.md` using pure Chinese labels (ZERO English CamelCase)."""
    lines: list[str] = [
        "## 一、材料学顶层全景本体八模块职责与平台覆盖总览",
        "",
        "### 1.1 八模块职责边界",
        "",
        "| 模块 | 顶层域 | 职责范围 | 不含内容（负边界） |",
        "| --- | --- | --- | --- |",
    ]
    for mod in ATLAS_MODULES:
        dom_cn = "客观本体域" if mod["domain"] == "ontic" else "认知观测域"
        lines.append(
            f"| {mod['id']} {mod['name']} | {dom_cn} | {mod['boundary_summary']} | {mod['negative_boundary']} |"
        )
    lines.append("")

    cov = load_panorama_coverage_readonly(data_dir)
    matrix = cov.get("mounted_matrix") or {}
    if matrix:
        lines.append("### 1.2 全平台已建与未建模块覆盖矩阵")
        lines.append("")
        hdr = "| 材料领域 | " + " | ".join(f"{m['id']} {m['name']}" for m in ATLAS_MODULES) + " |"
        sep = "| --- | " + " | ".join("---" for _ in ATLAS_MODULES) + " |"
        lines.extend([hdr, sep])
        dname_map: dict[str, str] = {}
        for mod_item in cov.get("modules") or []:
            for card in mod_item.get("cards") or []:
                did = str(card.get("domain_id") or "")
                if did:
                    dname_map[did] = str(card.get("domain_name") or did)
        for did, row in matrix.items():
            label = dname_map.get(did, did)
            cells = [
                f"{int(row.get(mid, 0))} 项" if int(row.get(mid, 0)) > 0 else "未建"
                for mid in ATLAS_MODULE_IDS
            ]
            lines.append(f"| {label} | " + " | ".join(cells) + " |")
        lines.append("")

    scope_dids = [str(s.get("domain_id") or "").strip() for s in scopes if s.get("domain_id")]
    if scope_dids:
        seen_sids: set[str] = set()
        sess_lines: list[str] = []
        for did in dict.fromkeys(scope_dids):
            try:
                from workbench.qa_engine.sessions import list_sessions

                rows = list_sessions(data_dir, domain_id=did)
            except Exception:  # noqa: BLE001
                rows = []
            for s in rows[:8]:
                sid = str(s.get("session_id") or "")
                if not sid or sid in seen_sids:
                    continue
                seen_sids.add(sid)
                mid = normalize_module_id(s.get("module_id"))
                mlabel = f"{mid} {module_label(mid)}" if mid else "全域统一"
                title = str(s.get("title") or "未命名会话").replace("|", "/")
                mcnt = int(s.get("message_count") or 0)
                sess_lines.append(f"- {title}（范围：{mlabel}，消息数：{mcnt}）")
        if sess_lines:
            lines.append("### 1.3 同材料已有问答会话摘要")
            lines.append("")
            lines.extend(sess_lines[:10])
            lines.append("")

    return lines


__all__ = [
    "BANNED_BOUNDARY_JARGON",
    "build_module_lock_prompt_rules",
    "detect_out_of_module_redirect",
    "extract_primary_locked_module",
    "format_module_redirect_markdown",
    "render_panorama_overview_catalog_layer",
]
