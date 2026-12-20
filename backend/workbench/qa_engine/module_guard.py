"""QA single-module boundary prompt builder, generic offline cross-module detector, and redirect formatter.

In online LLM mode, the model relies purely on `CATALOG.md` Layer 1 (`M1–M8` responsibilities &
coverage matrix) and the restricted Layer 2 module catalog to decide out-of-module redirects.
The lightweight dimension matcher below exists solely for deterministic offline stub turns and uses
purely cross-industry `M1–M8` top-level ontological dimension words (zero material-specific metrics).
Strictly avoids English CamelCase ontology terms in all prompt rules and user-facing prose.
"""

from __future__ import annotations

import json
from pathlib import Path
import re
from typing import Any

from workbench.qa_engine.graph_loader import load_panorama_coverage_readonly
from workbench.meta_schema.atlas_v1 import (
    ATLAS_MODULES,
    ATLAS_MODULE_BY_ID,
    ATLAS_MODULE_IDS,
    module_label,
    normalize_module_id,
)

# Pure cross-industry top-level M1–M8 dimension cues for offline stub routing only.
_GENERIC_DIMENSION_SIGNALS: dict[str, tuple[tuple[str, int], ...]] = {
    "M5": (
        ("服役寿命", 4), ("服役失效", 4), ("服役表现", 4), ("在役衰减", 4), ("长期服役", 4),
        ("蠕变", 4), ("应力腐蚀", 4), ("疲劳寿命", 4), ("失效寿命", 4), ("失效演化", 4),
        ("服役", 3), ("在役", 3), ("老化", 3), ("耐久", 3), ("疲劳", 3), ("磨损", 2),
        ("腐蚀", 2), ("衰减", 2), ("寿命", 2), ("失效", 2),
    ),
    "M6": (
        ("表征手段", 4), ("表征工具", 4), ("表征仪器", 4), ("检测设备", 4), ("测试设备", 4),
        ("分析仪器", 4), ("衍射仪", 4), ("光谱仪", 4), ("显微镜", 4), ("试验机", 4),
        ("xrd", 4), ("sem", 4), ("tem", 4), ("ebsd", 4), ("eds", 3), ("xps", 4),
        ("epma", 4), ("icp", 3), ("电镜", 3), ("仪器", 3), ("工具", 2), ("手段", 2),
        ("传感器", 3), ("校准", 3), ("分析方法", 3), ("算法模型", 3), ("mcp", 3),
    ),
    "M7": (
        ("金相检验", 4), ("表征测试", 4), ("表征活动", 4), ("表征过程", 4), ("检测活动", 4),
        ("检测流程", 4), ("试验流程", 4), ("测试流程", 4), ("实验步骤", 4), ("测量过程", 4),
        ("认知活动", 4), ("金相", 3), ("表征", 3), ("取样", 3), ("制样", 3),
        ("检验", 2), ("仿真", 3), ("dft", 3), ("分子动力学", 3),
        ("怎么测", 3), ("如何测", 3), ("怎么检测", 3), ("如何检测", 3),
    ),
    "M8": (
        ("原始数据", 4), ("观测数据", 4), ("数据集", 4), ("检测报告", 4), ("检验证书", 4),
        ("合格判定", 4), ("不合格判定", 4), ("验收判据", 4), ("测量结果", 3), ("原始谱图", 4),
        ("谱图", 3), ("不确定度", 3), ("量值", 3), ("单位换算", 3), ("统计汇总", 3),
    ),
    "M3": (
        ("晶体结构", 4), ("空间群", 4), ("晶胞参数", 4), ("显微组织", 4), ("微观组织", 4),
        ("多尺度结构", 4), ("晶粒度", 4), ("晶粒尺寸", 4), ("晶粒", 3), ("晶界", 3),
        ("孔隙率", 3), ("形貌", 3), ("界面相", 3), ("相组成", 3), ("晶相", 3),
        ("物相", 3), ("析出相", 3), ("夹杂物", 3),
    ),
    "M4": (
        ("本征性能", 4), ("固有性能", 4), ("力学性能", 3), ("物理量", 3), ("量种", 3),
        ("强度", 3), ("韧性", 3), ("硬度", 3), ("电导率", 3), ("电阻率", 3),
        ("弹性模量", 4), ("密度", 2), ("容量", 2), ("效率", 2),
    ),
    "M1": (
        ("化学成分", 4), ("成分区间", 4), ("成分与配方", 4), ("牌号成分", 4), ("配方设计", 4),
        ("配方", 3), ("配比", 3), ("前驱体", 3), ("掺杂", 3), ("化学式", 3),
        ("原料", 2), ("组分", 2), ("牌号", 2),
    ),
    "M2": (
        ("制备与工艺", 4), ("工艺路线", 4), ("工艺参数", 4), ("热加工制度", 4), ("温区曲线", 4),
        ("热处理", 3), ("制造", 2), ("加工", 2), ("工艺", 2), ("工序", 2),
        ("制备", 2), ("合成", 2), ("气氛", 2), ("升温", 2), ("保温", 2),
    ),
}

_ASK_TARGET_CUES = (
    "如何", "怎么", "怎样", "哪些", "什么", "多少", "方法", "手段", "仪器", "设备", "流程", "规律", "机理", "寿命", "分析", "报告",
)


def _score_text_for_module(text: str, signals: tuple[tuple[str, int], ...]) -> int:
    low = (text or "").lower()
    total = 0
    for kw, weight in signals:
        kw_low = kw.lower()
        if kw_low.isascii() and len(kw_low) <= 4:
            if re.search(rf"(?:^|[^a-z]){re.escape(kw_low)}(?:$|[^a-z])", low):
                total += weight
        elif kw_low in low:
            total += weight
    return total


def extract_primary_locked_module(scopes: list[dict[str, Any]]) -> dict[str, str] | None:
    """Return first locked module scope dict `{domain_id, display_name, version, module_id, module_name}` or None."""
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
    """Generate concise pure-Chinese single-module boundary & redirect prompt block."""
    locked = extract_primary_locked_module(scopes)
    if locked is None:
        return ""
    mid = locked["module_id"]
    mname = locked["module_name"]
    dname = locked["display_name"]
    did = locked["domain_id"]
    mod = ATLAS_MODULE_BY_ID[mid]
    ws_note = (
        "（即使本轮「联网补充」已开启，也不得对跨模块问题调用联网检索脚本！）"
        if web_search_enabled
        else ""
    )
    return (
        "\n【单模块严格边界与跨模块分流铁律（高于一切补充检索规则）】\n"
        f"- 当前会话唯一锁定范围：**{dname} · {mid} {mname}**。\n"
        f"- 本模块允许回答的范围：{mod['boundary_summary']}\n"
        f"- 本模块严禁越界代答的范围：{mod['negative_boundary']}\n"
        "- 当用户提问明确落在其他独立模块（对照 `./CATALOG.md` 第一层八模块职责表判定）：\n"
        f"  1. **严禁越界代答**{ws_note}，**严禁**调用联网检索工具补充跨模块内容；\n"
        f"  2. 直接对照《材料学顶层全景本体（M1–M8）》说明该问题归属的目标模块 `M_target`，并依据 `./CATALOG.md` 第一层平台覆盖矩阵说明 `{dname} · M_target` 当前是已建图还是未建图；\n"
        "  3. 在回复末尾**必须**输出一个标准 ```qa-module-redirect JSON 代码块（仅使用中文名称与模块编号，严禁英文驼峰类名）：\n"
        "```qa-module-redirect\n"
        f'{{"domain_id":"{did}","domain_name":"{dname}","current_module_id":"{mid}","current_module_name":"{mname}","target_module_id":"M6","target_module_name":"工具与手段","target_status":"mounted","target_version":"{locked["version"]}","target_term_count":0,"target_session_id":null,"reason":"说明归属原因","question":"原问题"}}\n'
        "```\n"
        "  （其中 `target_status` 为 `mounted` 当且仅当 `./CATALOG.md` 覆盖矩阵显示该材料目标模块词项数 > 0，否则填 `unbuilt`。）\n"
        "- 仅当用户问题确实属于当前锁定模块内部时，才按下方正常馆藏检索与作答流程执行；「联网补充」也仅限补充当前锁定模块范围内的细节。\n"
    )


def detect_out_of_module_redirect(
    data_dir: Path,
    scopes: list[dict[str, Any]],
    question: str,
) -> dict[str, Any] | None:
    """Offline stub fallback detector using purely generic M1–M8 dimension stems."""
    locked = extract_primary_locked_module(scopes)
    if locked is None:
        return None
    q = (question or "").strip()
    if not q:
        return None

    cur_mid = locked["module_id"]
    did = locked["domain_id"]
    dname = locked["display_name"]
    cur_ver = locked["version"]

    cov = load_panorama_coverage_readonly(data_dir)
    mat_row = (cov.get("mounted_matrix") or {}).get(did) or {}
    cur_term_count = int(mat_row.get(cur_mid, 0))

    def _same_module_unbuilt_card() -> dict[str, Any]:
        cur_name = locked["module_name"]
        return {
            "domain_id": did,
            "domain_name": dname,
            "current_module_id": cur_mid,
            "current_module_name": cur_name,
            "target_module_id": cur_mid,
            "target_module_name": cur_name,
            "target_status": "unbuilt",
            "target_version": "",
            "target_term_count": 0,
            "target_session_id": None,
            "same_module_unbuilt": True,
            "reason": (
                f"当前锁定的「{dname} · {cur_mid} {cur_name}」模块图谱尚未建本体（馆藏 0 项知识条目）。"
                "为避免在无馆藏支撑下直接输出外部占位或无依据结论，请先启动该模块建本体；若您仅需参考公开资料，可点击下方按钮显式仅查外网。"
            ),
            "question": q,
        }

    scores = {
        mid: _score_text_for_module(q, _GENERIC_DIMENSION_SIGNALS[mid])
        for mid in ATLAS_MODULE_IDS
    }
    cur_score = scores[cur_mid]
    other_items = [(mid, sc) for mid, sc in scores.items() if mid != cur_mid and sc > 0]
    if not other_items:
        if cur_term_count == 0 and "[仅检索外部参考资料]" not in q:
            return _same_module_unbuilt_card()
        return None

    tie_priority = {"M5": 8, "M6": 7, "M7": 6, "M8": 5, "M3": 4, "M4": 3, "M1": 2, "M2": 1}
    other_items.sort(key=lambda kv: (kv[1], tie_priority.get(kv[0], 0)), reverse=True)
    target_mid, target_score = other_items[0]

    cur_row = ATLAS_MODULE_BY_ID[cur_mid]["domain"]
    explicit_cross_domain = (
        cur_row == "ontic"
        and target_mid in {"M5", "M6", "M7", "M8"}
        and target_score >= 4
        and any(cue in q for cue in _ASK_TARGET_CUES)
    )
    if (cur_score >= target_score and not explicit_cross_domain) or target_score < 3:
        if cur_term_count == 0 and "[仅检索外部参考资料]" not in q:
            return _same_module_unbuilt_card()
        return None

    term_count = int(mat_row.get(target_mid, 0))
    is_mounted = term_count > 0
    target_ver = cur_ver if is_mounted else ""
    if is_mounted:
        for mod_item in cov.get("modules") or []:
            if mod_item.get("module_id") == target_mid:
                for card in mod_item.get("cards") or []:
                    if card.get("domain_id") == did:
                        target_ver = str(card.get("version") or cur_ver)
                        break

    existing_session_id: str | None = None
    if is_mounted:
        try:
            from workbench.qa_engine.sessions import list_sessions

            for s in list_sessions(data_dir, domain_id=did, module_id=target_mid):
                if s.get("session_id"):
                    existing_session_id = str(s["session_id"])
                    break
        except Exception:  # noqa: BLE001
            existing_session_id = None

    tgt_name = module_label(target_mid)
    cur_name = locked["module_name"]
    tgt_boundary = ATLAS_MODULE_BY_ID[target_mid]["boundary_summary"]
    reason = (
        f"您询问的内容涉及「{tgt_name}」（{tgt_boundary}），"
        f"超出了当前会话锁定的「{dname} · {cur_mid} {cur_name}」职责边界。"
    )
    return {
        "domain_id": did,
        "domain_name": dname,
        "current_module_id": cur_mid,
        "current_module_name": cur_name,
        "target_module_id": target_mid,
        "target_module_name": tgt_name,
        "target_status": "mounted" if is_mounted else "unbuilt",
        "target_version": target_ver,
        "target_term_count": term_count,
        "target_session_id": existing_session_id,
        "reason": reason,
        "question": q,
    }


def format_module_redirect_markdown(redirect: dict[str, Any]) -> str:
    """Format pure-Chinese cross-module refusal explanation plus fenced `qa-module-redirect` block."""
    dname = redirect["domain_name"]
    cur_id = redirect["current_module_id"]
    cur_name = redirect["current_module_name"]
    tgt_id = redirect["target_module_id"]
    tgt_name = redirect["target_module_name"]
    status = redirect["target_status"]
    cnt = int(redirect.get("target_term_count") or 0)
    ver = str(redirect.get("target_version") or "").strip()

    if status == "mounted":
        ver_note = f"（版本 {ver}，已收录 {cnt} 项知识条目）" if ver else f"（已收录 {cnt} 项知识条目）"
        status_line = (
            f"对照平台馆藏总览，**「{dname} · {tgt_id} {tgt_name}」**模块图谱当前**已建图**{ver_note}。"
            "请点击下方分流卡片切换到该模块独立问答会话继续查询。"
        )
    else:
        status_line = (
            f"对照平台馆藏总览，**「{dname} · {tgt_id} {tgt_name}」**模块图谱当前**尚未建图（未建）**。"
            "请点击下方分流卡片前往「建本体」启动该模块图谱构建（已自动为您预填锁定材料、目标模块与当前问题议题）。"
        )

    payload_json = json.dumps(redirect, ensure_ascii=False, indent=2)
    return (
        f"无法回答该跨模块问题：当前会话锁定范围为 **{dname} · {cur_id} {cur_name}**。\n\n"
        f"对照**材料学顶层全景本体（M1–M8）**职责划分：{redirect['reason']}"
        f"即使开启联网补充，单模块问答也不越界代答其他模块的技术问题。\n\n"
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
                mlabel = f"{mid} {module_label(mid)}" if mid else "历史整域"
                title = str(s.get("title") or "未命名会话").replace("|", "/")
                mcnt = int(s.get("message_count") or 0)
                sess_lines.append(f"- {title}（模块：{mlabel}，消息数：{mcnt}）")
        if sess_lines:
            lines.append("### 1.3 同材料已有问答会话摘要")
            lines.append("")
            lines.extend(sess_lines[:10])
            lines.append("")

    return lines


__all__ = [
    "build_module_lock_prompt_rules",
    "detect_out_of_module_redirect",
    "extract_primary_locked_module",
    "format_module_redirect_markdown",
    "render_panorama_overview_catalog_layer",
]
