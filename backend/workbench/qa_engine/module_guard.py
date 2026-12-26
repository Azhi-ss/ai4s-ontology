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


def build_module_lock_prompt_rules(
    scopes: list[dict[str, Any]],
    *,
    web_search_enabled: bool = True,
) -> str:
    """Generate concise pure-Chinese single-module boundary & redirect prompt block (SA-9 / SA-10)."""
    locked = extract_primary_locked_module(scopes)
    if locked is None:
        return ""
    mid = locked["module_id"]
    mname = locked["module_name"]
    dname = locked["display_name"]
    did = locked["domain_id"]
    mod = ATLAS_MODULE_BY_ID[mid]
    plain_focus = _MODULE_PLAIN_FOCUS.get(mid, mod["boundary_summary"])
    ws_note = (
        "（即使本轮「联网补充」已开启，跨模块问题也不要调用联网检索脚本。）"
        if web_search_enabled
        else ""
    )
    return (
        "\n【知识库专题范围与跨库引导规范】\n"
        f"- 当前打开的知识库专题：**{dname} · {mid} {mname}**（{plain_focus}）。\n"
        f"- 本专题覆盖重点：{mod['boundary_summary']}\n"
        f"- 不在本专题展开的内容：{mod['negative_boundary']}\n"
        "- 当用户问题主干明显属于同材料的另一个知识库专题（对照 `./CATALOG.md` 第一层八模块说明判定）时，按以下 4 步处理：\n"
        "  1. **专有术语先查本域文献定准义，绝不望文生义臆测**：若问题包含行业专有术语或工艺俗称（如「一烧」「二烧」「在线淬火」「固溶时效」等），"
        "由于同材料本地文献已对 `library_read` 开放，请先调 1 次 `library_read(action='search', ...)`（可用相关核心工程词如烧结/预烧/成相/热处理检索）核实该术语在本材料领域的准确含义与路线区分，"
        "严禁不查文献按字面臆测成泛化词（例如严禁把磷酸铁锂行业里的「一烧」笼统答成泛化的「一次烧结工序」，而应准确点明它是相对「先低温预烧再高温二次烧结（二烧）」而言的**单次直接高温成相烧结**路线）。\n"
        f"  2. **简洁准确作定性说明（2–3 句）+ 不展开长篇参数/图解**{ws_note}：基于核实结果，用 2–3 句平实准确的工程语言点清核心定义与关键区分；"
        "不展开详尽工艺参数表/图解，且**不在正文中写 `[1]` 角标、将引文保持为空 `[]`**（调用 `submit_citations(citations=[])`）。\n"
        "  3. **用一句自然工程师语言引导切换（严禁内部黑话）**：\n"
        "     - 严禁输出「本会话锁定的是…范围」「锁定范围」「锁定模块」「越界代答」「职责边界」「表征执行事件」「被观测的…动作本身」「客观本体域」「认知观测域」「Ontic」「Epistemic」等内部术语；\n"
        f"     - 只需一句自然直白的话，例如：「当前打开的是『{mname}』知识库（{plain_focus}）；完整的温区曲线、设备工况与工艺对比收录在『目标专题』知识库，可点击下方建议条一键切换查看。」（若 `./CATALOG.md` 覆盖矩阵显示该目标专题尚未建库，则自然说明尚未建库、可点下方建议条前往新建）。\n"
        "  4. **在回复末尾必须输出标准 ```qa-module-redirect JSON 代码块**（仅用中文名称与模块编号，严禁英文驼峰类名，`reason` 用简短自然人话）：\n"
        "```qa-module-redirect\n"
        f'{{"domain_id":"{did}","domain_name":"{dname}","current_module_id":"{mid}","current_module_name":"{mname}","target_module_id":"<目标模块编号 M1..M8，严禁填 {mid}>","target_module_name":"<对应中文模块名称>","target_status":"<严格按 ./CATALOG.md 覆盖矩阵填写 mounted 或 unbuilt>","target_version":"<已建填对应版本号，未建填空串>","target_term_count":0,"target_session_id":null,"reason":"<一句话自然中文说明为何建议切换该知识库>","question":"<用户原问题>"}}\n'
        "```\n"
        "  （`target_status` 为 `mounted` 当且仅当 `./CATALOG.md` 覆盖矩阵显示该材料目标专题词项数 > 0，否则填 `unbuilt`。）\n"
        "- 当用户问题确实属于当前专题内部时，按正常本地文献检索与逐字引文核验流程完整作答。\n"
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
                f"「{dname} · {cur_name}」知识库目前尚未建立（0 项词条），暂未收录相关本地文献依据。"
                "建议先前往新建该专题知识库；如只需参考外部公开资料，可点击下方按钮单独检索外网。"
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
    tgt_focus = _MODULE_PLAIN_FOCUS.get(target_mid, ATLAS_MODULE_BY_ID[target_mid]["boundary_summary"])
    reason = (
        f"该问题主要涉及「{tgt_name}」（{tgt_focus}），"
        f"完整内容未收录在当前打开的「{dname} · {cur_name}」知识库中。"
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
    """Format natural engineer-facing cross-module guidance plus fenced `qa-module-redirect` block."""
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
    "BANNED_BOUNDARY_JARGON",
    "build_module_lock_prompt_rules",
    "detect_out_of_module_redirect",
    "extract_primary_locked_module",
    "format_module_redirect_markdown",
    "render_panorama_overview_catalog_layer",
]
