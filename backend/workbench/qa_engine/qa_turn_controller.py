"""Model-aware QA reasoning-tier routing, K-strike zero-hit circuit-breaker, and 0-token output anomaly checks."""

from __future__ import annotations

import json
import re
from typing import Any, Callable

_ALWAYS_THINK_GLM_RE = re.compile(r"glm-(?:5\.[3-9]|[6-9])", re.I)
_FENCED_RE = re.compile(r"```([a-zA-Z0-9_-]*)[ \t]*\n(.*?)```", re.DOTALL)
_NUM_RE = re.compile(r"\b\d+(?:\.\d+)?\b")
_REFUSAL_LEAD_RE = re.compile(
    r"(?:未涉及|未收录|没有记载|未见记载|无任何记载|未覆盖|没有[^。\n]{0,20}(?:原文|研究|数据|报道|文献|记录|成分标准))"
)
_REFUSAL_PHYS_NUM_RE = re.compile(
    r"\b\d+(?:\.\d+)?\s*(?:°\s*C|◦\s*C|℃|K|MPa|GPa|HV|J/mg|mAh/g|S/cm|min|h|°C/min|mm/s|mm/min|%)\b",
    re.I,
)


def resolve_qa_reasoning_effort(model_name: str, env_override: str = "") -> str | None:
    """Resolve valid reasoning_effort per model family; maps always-thinking GLM-5.3+ safely to `low`."""
    low_model = (model_name or "").strip().lower()
    raw = (env_override or "").strip().lower()

    if _ALWAYS_THINK_GLM_RE.search(low_model):
        # Upstream GLM-5.3/5.4 gateways reject `medium` and `none`/`off` with HTTP 400; only low/high/max are valid.
        if raw in {"low", "high", "max"}:
            return raw
        return "low"

    if not raw:
        return "medium"
    if raw in {"none", "null", "off"}:
        return None
    return raw


def wrap_tool_handlers_with_stall_breaker(
    tool_handlers: dict[str, Callable[[dict[str, Any], int], str]],
    *,
    zero_hit_threshold: int = 2,
) -> dict[str, Callable[[dict[str, Any], int], str]]:
    """Wrap QA native tool handlers with a K-strike zero-hit circuit-breaker and exact duplicate-call cache."""
    if not tool_handlers or "library_read" not in tool_handlers:
        return tool_handlers

    orig_read = tool_handlers["library_read"]
    state: dict[str, Any] = {"zero_hits": 0, "cache": {}}

    def _guarded_library_read(args: dict[str, Any], call_idx: int) -> str:
        cache_key = json.dumps(args or {}, sort_keys=True, ensure_ascii=False)
        if cache_key in state["cache"]:
            prev = state["cache"][cache_key]
            return (
                f"[harness 重复调用拦截] 参数与本轮先前调用完全一致，请直接复用已返回结果，勿重复检索。\n"
                f"上次摘要：{prev[:220]}"
            )

        out = orig_read(args, call_idx)
        state["cache"][cache_key] = out

        action = str((args or {}).get("action") or "").strip().lower()
        if action == "search":
            if out.startswith("0 命中"):
                state["zero_hits"] += 1
                if state["zero_hits"] >= zero_hit_threshold:
                    out += (
                        "\n[harness K-strike 零命中熔断提示] 已连续多次检索 0 命中："
                        "若目标工艺、牌号或标准号确实不在当前入库文献中，请立即停止检索，"
                        "调用 `submit_citations(citations=[])` 并直接简洁诚实拒答；"
                        "严禁继续翻阅无关文献或在拒答正文中粘贴无关路线的具体温度、时长、速率或配比数值。"
                    )
            else:
                state["zero_hits"] = 0
        return out

    wrapped = dict(tool_handlers)
    wrapped["library_read"] = _guarded_library_read
    return wrapped


def _norm_num(raw: str) -> str:
    try:
        v = float(raw)
        return str(int(v)) if v.is_integer() else f"{v:g}"
    except ValueError:
        return raw.strip()


def detect_qa_output_anomalies(
    *,
    answer_text: str,
    verified_citations: list[dict[str, Any]],
    redirect_objs: list[dict[str, Any]],
) -> list[str]:
    """Sub-5ms 0-token structural checks: empty fences, duplicated paragraphs, ungrounded charts, leaky refusals."""
    issues: list[str] = []
    answer = (answer_text or "").strip()
    if not answer:
        return issues

    # 1. Empty / stray JSON code fences (e.g. ```json {}```)
    for m in _FENCED_RE.finditer(answer):
        lang = m.group(1).strip().lower()
        body = m.group(2).strip()
        if lang in ("json", "") and body in ("", "{}", "[]"):
            issues.append(
                "empty_code_block: 回答末尾包含多余的空代码块（如 ```json {}```），请彻底删除并仅输出干净正文。"
            )
            break

    # 2. Duplicated paragraphs (>= 60 chars, Jaccard >= 0.85)
    prose = _FENCED_RE.sub("", answer).strip()
    paras = [re.sub(r"\s+", " ", p).strip() for p in re.split(r"\n\s*\n", prose) if len(p.strip()) >= 60]
    seen: list[str] = []
    for p in paras:
        dup_hit = False
        a_toks = set(re.findall(r"[\u4e00-\u9fff]{2}|[a-zA-Z0-9]+", p.lower()))
        for prev in seen:
            if p == prev:
                dup_hit = True
                break
            b_toks = set(re.findall(r"[\u4e00-\u9fff]{2}|[a-zA-Z0-9]+", prev.lower()))
            if a_toks and b_toks and (len(a_toks & b_toks) / max(1, len(a_toks | b_toks))) >= 0.85:
                dup_hit = True
                break
        if dup_hit:
            issues.append("duplicated_prose: 检测到重复粘贴的正文段落，请去重后仅输出一份精炼完整回答。")
            break
        seen.append(p)

    # 3. Chart numeric grounding against verified verbatim quotes
    ver_quotes = [
        str(c.get("quote") or "")
        for c in (verified_citations or [])
        if isinstance(c, dict) and c.get("source_type") == "library" and c.get("quote_kind") == "verbatim_quote"
    ]
    quote_nums = {_norm_num(n) for q in ver_quotes for n in _NUM_RE.findall(q)}
    ungrounded_chart: list[str] = []
    for m in _FENCED_RE.finditer(answer):
        if m.group(1).strip().lower() != "qa-chart":
            continue
        try:
            obj = json.loads(m.group(2).strip())
        except Exception:
            continue
        for ser in obj.get("series") or []:
            if not isinstance(ser, dict):
                continue
            for val in ser.get("data") or []:
                if isinstance(val, (int, float)):
                    if _norm_num(str(val)) not in quote_nums:
                        ungrounded_chart.append(str(val))
    if ungrounded_chart:
        issues.append(
            f"ungrounded_chart_numbers({sorted(set(ungrounded_chart))[:6]}): "
            "```qa-chart 中包含未在已核验逐字引句中出现的数值，请删除无依据数据点并仅保留原文实测值。"
        )

    # 4. Honest refusal padded with unrelated craft numeric parameters
    if not redirect_objs and not verified_citations and _REFUSAL_LEAD_RE.search(prose[:360]):
        num_hits = _REFUSAL_PHYS_NUM_RE.findall(prose)
        if num_hits:
            issues.append(
                f"refusal_padded_with_unrelated_numbers({num_hits[:4]}): "
                "既已判定入库文献未涉及所问目标且无引文，请删除拒答正文中夹带的无关替代工艺具体温度/时长/速率/配比数值，"
                "仅简洁说明未覆盖及后续补充建议。"
            )

    return issues


__all__ = [
    "detect_qa_output_anomalies",
    "resolve_qa_reasoning_effort",
    "wrap_tool_handlers_with_stall_breaker",
]
