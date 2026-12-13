"""Scripted offline FreeHand Chat provider and tool-output tail parsers."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from workbench.qa_engine.freehand_runtime import providers as fh_providers
from workbench.qa_engine.offline_bash import (
    approx_tokens,
    format_evidence_ref,
    plan_offline_queries_for_scopes,
)

_EXIT_TAIL_RE = re.compile(r"\n?\[exit (-?\d+), ([\d.]+)s\]\s*$")
_TIMEOUT_TAIL_RE = re.compile(r"\n?\[killed after \d+s timeout\]\s*$")


def _strip_freehand_tail(tool_output: str) -> str:
    cleaned = _EXIT_TAIL_RE.sub("", tool_output or "")
    cleaned = _TIMEOUT_TAIL_RE.sub("", cleaned)
    return cleaned.strip()


def _parse_tool_meta(
    result_text: str, hook_info: tuple[int, int] | None, fallback_ms: int
) -> tuple[int, int, bool]:
    truncated = ("chars truncated" in result_text) or ("bytes omitted" in result_text)
    if hook_info is not None:
        return hook_info[0], hook_info[1], truncated
    m = _EXIT_TAIL_RE.search(result_text)
    if m:
        return int(m.group(1)), int(round(float(m.group(2)) * 1000)), truncated
    if _TIMEOUT_TAIL_RE.search(result_text):
        return 124, fallback_ms, True
    return (
        1 if "failed (" in result_text or "invalid argument" in result_text else 0,
        fallback_ms,
        truncated,
    )


class ScriptedOfflineChatProvider(fh_providers.Chat):
    """Scripted Chat provider for offline/test runs across 1..N locked scopes without API calls."""

    def __init__(
        self,
        *,
        data_dir: Path,
        domain_id: str = "",
        domain_name: str = "",
        version: str = "",
        scopes: list[dict[str, str]] | None = None,
        question: str,
    ) -> None:
        self.data_dir = data_dir
        if scopes:
            self.scopes = [
                {
                    "domain_id": str(s["domain_id"]).strip(),
                    "version": str(s.get("version") or "").strip(),
                    "display_name": str(
                        s.get("display_name") or s.get("domain_name") or s["domain_id"]
                    ).strip(),
                }
                for s in scopes
                if s.get("domain_id")
            ]
        else:
            self.scopes = [
                {
                    "domain_id": domain_id,
                    "version": version,
                    "display_name": domain_name or domain_id,
                }
            ]
        self.domain_id = self.scopes[0]["domain_id"]
        self.domain_name = self.scopes[0]["display_name"]
        self.version = self.scopes[0]["version"]
        self._display_by_domain = {s["domain_id"]: s["display_name"] for s in self.scopes}
        self.question = question.strip()
        self._round = 0
        self._base_item_count = 0

    def _collect_turn_tool_outputs(self, items: list[dict[str, Any]]) -> list[str]:
        return [
            str(it.get("content") or "")
            for it in items[self._base_item_count :]
            if it.get("role") == "tool"
        ]

    def _scope_prefix(self, dom: str, ver: str) -> str:
        if len(self.scopes) <= 1:
            return ""
        dname = self._display_by_domain.get(dom, dom)
        return f"【{dname} ({dom} @ {ver})】"

    @staticmethod
    def _format_offline_evidence_tail(ev: dict[str, Any]) -> str:
        ev_q = str(ev.get("quote") or "").strip()
        if not ev_q or ev.get("source_id") == "S0":
            return ""
        ev_qk = ev.get("quote_kind") or "verbatim_quote"
        ev_loc = str(ev.get("location") or "").strip()
        loc_str = f"（{ev_loc}）" if ev_loc else ""
        if ev_qk == "source_summary" or ev_q.endswith("…"):
            return f"；来源摘要/归纳{loc_str}：{ev_q}"
        return f"；原文引句{loc_str}：“{ev_q}”"

    def _extract_sections(self, outputs: list[str]) -> list[str]:
        sections: list[str] = []
        multi = len(self.scopes) > 1
        for raw in outputs:
            cleaned = _strip_freehand_tail(raw)
            if not cleaned.startswith("{"):
                continue
            try:
                parsed = json.loads(cleaned)
            except json.JSONDecodeError:
                continue
            dom = str(parsed.get("domain_id") or self.domain_id)
            ver = str(parsed.get("version") or self.version)
            prefix = self._scope_prefix(dom, ver)
            dom_tag = f" ({self._display_by_domain.get(dom, dom)} · {dom} @ {ver})" if multi else ""
            if parsed.get("paths") or parsed.get("schema_constraint_paths"):
                recorded_rows = [
                    p
                    for p in (parsed.get("paths") or [])
                    if p.get("layer") != "literature_sample"
                ]
                sample_rows = [
                    p
                    for p in (parsed.get("paths") or [])
                    if p.get("layer") == "literature_sample"
                ]
                schema_rows = parsed.get("schema_constraint_paths") or []
                for p0 in recorded_rows[:2]:
                    chain = " → ".join(
                        f"[{n['name']} · {n['code']}]" for n in p0.get("nodes", [])
                    )
                    heading = (
                        f"{prefix}**关联关系链路（{p0['hops']} 跳）：**"
                        if p0.get("layer") == "schema_constraint"
                        else f"{prefix}**已收录关联路径（{p0['hops']} 跳）：**"
                    )
                    sections.append(f"{heading}\n{chain}")
                for s0 in sample_rows[:2]:
                    ref_parts = [p for p in (s0.get("doi"), s0.get("location")) if p]
                    ref_tag = f"（{' / '.join(ref_parts)}）" if ref_parts else ""
                    sections.append(
                        f"{prefix}**文献抽取记录{ref_tag}：**\n{s0.get('summary') or ''}"
                    )
                for sc in schema_rows[:2]:
                    chain = " → ".join(
                        f"[{n['name']} · {n['code']}]" for n in sc.get("nodes", [])
                    )
                    sections.append(
                        f"{prefix}**关联关系链路（{sc['hops']} 跳）：**\n{chain}"
                    )
            elif parsed.get("allowed_schema_relations"):
                rel_lines = []
                for rel in parsed["allowed_schema_relations"][:3]:
                    src_txt = "、".join(rel.get("source") or [])
                    tgt_txt = "、".join(rel.get("target") or [])
                    rel_lines.append(
                        f"- {rel.get('name')} ({rel.get('code')})：{src_txt} → {tgt_txt}"
                    )
                if rel_lines:
                    sections.append(
                        f"{prefix}**本体收录关联关系：**\n" + "\n".join(rel_lines)
                    )
            elif parsed.get("found"):
                ev_list = parsed.get("evidence") or []
                ev = ev_list[0] if ev_list else {}
                ref = format_evidence_ref(ev, parsed.get("source_note") or "")
                if ref:
                    q_tail = self._format_offline_evidence_tail(ev)
                    sections.append(
                        f"- {prefix}**[{parsed['name']} · {parsed['code']}]**{dom_tag}："
                        f"{parsed.get('definition') or '已受控词项'}{q_tail} [{parsed['code']} @ {ver} | {ref}]"
                    )
            elif parsed.get("hits"):
                for h in parsed["hits"][:3]:
                    ev_l = h.get("evidence") or []
                    ev0 = ev_l[0] if ev_l else {}
                    ref = format_evidence_ref(ev0, h.get("source_note") or "")
                    if ref:
                        q_tail = self._format_offline_evidence_tail(ev0)
                        sections.append(
                            f"- {prefix}**[{h['name']} · {h['code']}]**{dom_tag}："
                            f"{h.get('definition') or '已受控词项'}{q_tail} [{h['code']} @ {ver} | {ref}]"
                        )
            elif parsed.get("source_id") and isinstance(parsed.get("blocks"), list):
                p_sid = str(parsed["source_id"])
                p_title = str(parsed.get("title") or p_sid)
                blks = parsed.get("blocks") or []
                if blks:
                    b0 = blks[0]
                    b_loc = str(b0.get("location") or "¶1")
                    b_txt = str(b0.get("text") or "").strip()
                    sections.append(
                        f"- {prefix}**{p_title}**（{p_sid}）：原文段落（{b_loc}）：“{b_txt}” "
                        f"[文献: {p_sid} @ {dom} | {b_loc}]"
                    )
        return sections

    def send(self, agent: Any, token: str | None, kind: str) -> dict[str, Any]:
        body = self.body(agent)
        agent.sending(body, "messages")
        in_tok = approx_tokens(json.dumps(body.get("messages") or [], ensure_ascii=False))
        cached_tok = int(in_tok * 0.5) if self._round > 0 else 0

        if self._round == 0:
            self._base_item_count = len(agent.items)
            self._round += 1
            planned = plan_offline_queries_for_scopes(
                self.data_dir, self.scopes, self.question
            )
            tool_calls = [
                {
                    "id": f"call_offline_{idx}",
                    "type": "function",
                    "function": {
                        "name": "bash",
                        "arguments": json.dumps(
                            {"command": cmd, "description": desc}, ensure_ascii=False
                        ),
                    },
                }
                for idx, (cmd, desc) in enumerate(planned, start=1)
            ]
            msg: dict[str, Any] = {"role": "assistant", "content": "", "tool_calls": tool_calls}
            out_tok = approx_tokens(json.dumps(tool_calls, ensure_ascii=False))
            return {
                "output": msg,
                "usage": {
                    "input_tokens": in_tok,
                    "input_tokens_details": {"cached_tokens": cached_tok, "cache_write_tokens": 0},
                    "output_tokens": out_tok,
                    "output_tokens_details": {"reasoning_tokens": 0},
                },
                "model": agent.cfg.get("model"),
                "status": "completed",
                "refusal": None,
                "incomplete_details": None,
            }

        self._round += 1
        outputs = self._collect_turn_tool_outputs(agent.items)
        sections = self._extract_sections(outputs)

        if sections:
            answer = "\n\n".join(sections)
        else:
            locked_desc = "、".join(
                f"`{s['display_name']} ({s['domain_id']} @ {s['version']})`"
                for s in self.scopes
            )
            answer = (
                f"当前本体版本未收录：在已锁定的图谱范围 {locked_desc} "
                f"中未检索到与「{self.question}」匹配且带有效文献/来源依据的受控词项。"
            )

        for i in range(0, len(answer), 24):
            agent._on_stream("response.output_text.delta", {"delta": answer[i : i + 24]})
        agent._on_stream("response.output_item.done", {})
        agent._on_stream("response.completed", {})

        out_tok = approx_tokens(answer)
        return {
            "output": {"role": "assistant", "content": answer},
            "usage": {
                "input_tokens": in_tok,
                "input_tokens_details": {"cached_tokens": cached_tok, "cache_write_tokens": 0},
                "output_tokens": out_tok,
                "output_tokens_details": {"reasoning_tokens": 0},
            },
            "model": agent.cfg.get("model"),
            "status": "completed",
            "refusal": None,
            "incomplete_details": None,
        }
