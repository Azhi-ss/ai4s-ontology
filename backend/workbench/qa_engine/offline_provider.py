"""Scripted offline FreeHand Chat provider and tool-output tail parsers."""

from __future__ import annotations

import json
from pathlib import Path
import re
from typing import Any

from workbench.qa_engine.freehand_runtime import providers as fh_providers
from workbench.qa_engine.module_guard import (
    detect_out_of_module_redirect,
    format_module_redirect_markdown,
)
from workbench.qa_engine.offline_bash import (
    approx_tokens,
    plan_offline_queries_for_scopes,
)

_EXIT_TAIL_RE = re.compile(r"\n?\[exit (-?\d+), ([\d.]+)s\]\s*$")
_TIMEOUT_TAIL_RE = re.compile(r"\n?\[killed after \d+s timeout\]\s*$")
_ABSURD_REFUSAL_KEYWORDS = ("暗物质", "超光速", "永动机", "魔法阵")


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


def _bash_tool_call(call_id: str, command: str, description: str) -> dict[str, Any]:
    return {
        "id": call_id,
        "type": "function",
        "function": {
            "name": "bash",
            "arguments": json.dumps(
                {"command": command, "description": description}, ensure_ascii=False
            ),
        },
    }


class ScriptedOfflineChatProvider(fh_providers.Chat):
    """Scripted Chat provider for deterministic offline/E2E runs producing pure domain prose & `citations.json`."""

    def __init__(
        self,
        *,
        data_dir: Path,
        domain_id: str = "",
        domain_name: str = "",
        version: str = "",
        scopes: list[dict[str, str]] | None = None,
        question: str,
        web_search_enabled: bool = True,
    ) -> None:
        self.data_dir = data_dir
        if scopes:
            self.scopes = []
            for s in scopes:
                if not s.get("domain_id"):
                    continue
                entry: dict[str, str] = {
                    "domain_id": str(s["domain_id"]).strip(),
                    "version": str(s.get("version") or "").strip(),
                    "display_name": str(
                        s.get("display_name") or s.get("domain_name") or s["domain_id"]
                    ).strip(),
                }
                if s.get("module_id"):
                    entry["module_id"] = str(s["module_id"]).strip()
                self.scopes.append(entry)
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
        self.web_search_enabled = bool(web_search_enabled)
        self._round = 0
        self._base_item_count = 0
        self._did_web_search = False
        self._pending_answer: str | None = None
        self._module_redirect = detect_out_of_module_redirect(
            self.data_dir, self.scopes, self.question
        )

    def _collect_turn_tool_outputs(self, items: list[dict[str, Any]]) -> list[str]:
        return [
            str(it.get("content") or "")
            for it in items[self._base_item_count :]
            if it.get("role") == "tool"
        ]

    def _scope_prefix(self, dom: str) -> str:
        if len(self.scopes) <= 1:
            return ""
        dname = self._display_by_domain.get(dom, dom)
        return f"【{dname}】"

    def _extract_sections_and_citations(
        self, outputs: list[str]
    ) -> tuple[list[str], list[dict[str, Any]]]:
        sections: list[str] = []
        citations: list[dict[str, Any]] = []
        ref_by_key: dict[str, int] = {}

        def _register_lib_cite(
            dom: str,
            sid: str,
            loc: str,
            quote: str,
            qkind: str,
            doi: str | None = None,
        ) -> int | None:
            clean_sid = (sid or "").strip()
            if not clean_sid or clean_sid.upper() == "S0":
                return None
            key = f"lib:{dom}:{clean_sid}:{loc}"
            if key in ref_by_key:
                return ref_by_key[key]
            ref_no = len(citations) + 1
            ref_by_key[key] = ref_no
            rec: dict[str, Any] = {
                "ref": ref_no,
                "source_type": "library",
                "domain_id": dom,
                "source_id": clean_sid,
                "location": loc,
                "quote_kind": qkind,
            }
            if doi:
                rec["doi"] = doi
            if qkind == "verbatim_quote" and quote and not quote.endswith("…"):
                rec["quote"] = quote
            else:
                rec["quote"] = ""
                rec["summary"] = quote
            citations.append(rec)
            return ref_no

        for raw in outputs:
            cleaned = _strip_freehand_tail(raw)
            if not cleaned.startswith("{"):
                continue
            try:
                parsed = json.loads(cleaned)
            except json.JSONDecodeError:
                continue

            # Check if this output came from `qa_search.py search`
            if parsed.get("academic_results") is not None or parsed.get("web_results") is not None:
                ext_items = list(parsed.get("academic_results") or []) + list(
                    parsed.get("web_results") or []
                )
                for ext in ext_items[:2]:
                    u = str(ext.get("url") or "").strip()
                    t = str(ext.get("title") or "").strip()
                    snip = str(ext.get("snippet") or "").strip()
                    if not u or not t:
                        continue
                    ref_no = len(citations) + 1
                    citations.append(
                        {
                            "ref": ref_no,
                            "source_type": "web",
                            "title": t,
                            "url": u,
                            "snippet": snip,
                            "source_label": str(ext.get("source_label") or "External"),
                        }
                    )
                    sections.append(
                        f"- **{t}**：{snip or '外部检索技术资料要点。'} [{ref_no}]"
                    )
                continue

            dom = str(parsed.get("domain_id") or self.domain_id)
            prefix = self._scope_prefix(dom)
            if parsed.get("paths") or parsed.get("schema_constraint_paths"):
                recorded_rows = [
                    p
                    for p in (parsed.get("paths") or [])
                    if p.get("layer") != "literature_sample"
                ]
                schema_rows = parsed.get("schema_constraint_paths") or []
                seen_chains: set[str] = set()
                chain_lines: list[str] = []
                for p0 in (recorded_rows + schema_rows)[:6]:
                    nodes = p0.get("nodes") or []
                    edges = p0.get("edges") or []
                    if edges and len(nodes) == len(edges) + 1:
                        node_label = lambda n: str(n.get("name") or "") if isinstance(n, dict) else str(n or "")
                        parts: list[str] = [node_label(nodes[0])]
                        for idx_e, ed in enumerate(edges):
                            if isinstance(ed, dict):
                                rname = str(ed.get("relation_name") or "").strip()
                            else:
                                raw_ed = str(ed or "").strip()
                                rel_m = re.search(r"-\[(?:reverse:)?([^(\]]+)(?:\([^)]*\))?\]->", raw_ed)
                                rname = rel_m.group(1).strip() if rel_m else ""
                            tgt_name = node_label(nodes[idx_e + 1]).strip()
                            if rname:
                                parts.append(f"—[{rname}]→ {tgt_name}")
                            else:
                                parts.append(f"→ {tgt_name}")
                        chain = " ".join(p for p in parts if p)
                    else:
                        chain = " → ".join(
                            (str(n.get("name") or "") if isinstance(n, dict) else str(n or ""))
                            for n in nodes
                            if (n.get("name") if isinstance(n, dict) else n)
                        )
                    if chain and chain not in seen_chains:
                        seen_chains.add(chain)
                        chain_lines.append(f"- {chain}")
                if chain_lines:
                    header = f"{prefix}**工艺与技术衔接链路（离线确定性汇总）：**"
                    existing_hdr_idx = next(
                        (i for i, s in enumerate(sections) if s.startswith(header)),
                        -1,
                    )
                    if existing_hdr_idx < 0:
                        sections.append(header + "\n" + "\n".join(chain_lines))
                    else:
                        cur_lines = set(sections[existing_hdr_idx].splitlines())
                        fresh_lines = [ln for ln in chain_lines if ln not in cur_lines]
                        if fresh_lines:
                            sections[existing_hdr_idx] = (
                                sections[existing_hdr_idx] + "\n" + "\n".join(fresh_lines)
                            )
            elif parsed.get("found"):
                ev_list = [
                    e for e in (parsed.get("evidence") or []) if e.get("source_id") != "S0"
                ]
                ev = ev_list[0] if ev_list else {}
                ev_q = str(ev.get("quote") or "").strip()
                ev_qk = str(ev.get("quote_kind") or "verbatim_quote")
                ev_loc = str(ev.get("location") or "").strip()
                ref_no = _register_lib_cite(
                    dom,
                    str(ev.get("source_id") or ""),
                    ev_loc,
                    ev_q,
                    ev_qk,
                    ev.get("doi"),
                )
                ref_mark = f" [{ref_no}]" if ref_no else ""
                loc_str = f"（{ev_loc}）" if ev_loc else ""
                if ev_q and (ev_qk == "source_summary" or ev_q.endswith("…")):
                    tail = f"；来源摘要{loc_str}：{ev_q}"
                elif ev_q:
                    tail = f"；原文记载{loc_str}：“{ev_q}”"
                else:
                    tail = ""
                sections.append(
                    f"- {prefix}**{parsed['name']}**：{parsed.get('definition') or '核心工艺概念'}{tail}{ref_mark}"
                )
            elif parsed.get("hits"):
                raw_hits = list(parsed["hits"])
                has_entity_hit = any(h.get("kind") == "entity" for h in raw_hits)
                filtered_hits = (
                    [h for h in raw_hits if h.get("kind") != "attribute"]
                    if has_entity_hit
                    else raw_hits
                )
                for h in filtered_hits[:3]:
                    ev_l = [e for e in (h.get("evidence") or []) if e.get("source_id") != "S0"]
                    ev0 = ev_l[0] if ev_l else {}
                    ev_q = str(ev0.get("quote") or "").strip()
                    ev_qk = str(ev0.get("quote_kind") or "verbatim_quote")
                    ev_loc = str(ev0.get("location") or "").strip()
                    ref_no = _register_lib_cite(
                        dom,
                        str(ev0.get("source_id") or ""),
                        ev_loc,
                        ev_q,
                        ev_qk,
                        ev0.get("doi"),
                    )
                    if not ref_no:
                        continue
                    loc_str = f"（{ev_loc}）" if ev_loc else ""
                    if ev_q and (ev_qk == "source_summary" or ev_q.endswith("…")):
                        tail = f"；来源摘要{loc_str}：{ev_q}"
                    elif ev_q:
                        tail = f"；原文记载{loc_str}：“{ev_q}”"
                    else:
                        tail = ""
                    sections.append(
                        f"- {prefix}**{h['name']}**：{h.get('definition') or '领域技术要点'}{tail} [{ref_no}]"
                    )
            elif parsed.get("source_id") and isinstance(parsed.get("blocks"), list):
                p_sid = str(parsed["source_id"])
                p_title = str(parsed.get("title") or p_sid)
                blks = parsed.get("blocks") or []
                if blks:
                    b0 = blks[0]
                    b_loc = str(b0.get("location") or "¶1")
                    b_txt = str(b0.get("text") or "").strip()
                    ref_no = _register_lib_cite(dom, p_sid, b_loc, b_txt, "verbatim_quote")
                    ref_mark = f" [{ref_no}]" if ref_no else ""
                    sections.append(
                        f"- {prefix}**{p_title}**：原文段落（{b_loc}）：“{b_txt}”{ref_mark}"
                    )
        return sections, citations

    def _emit_final_answer(
        self, agent: Any, answer: str, in_tok: int, cached_tok: int
    ) -> dict[str, Any]:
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

    def send(self, agent: Any, token: str | None, kind: str) -> dict[str, Any]:
        body = self.body(agent)
        agent.sending(body, "messages")
        in_tok = approx_tokens(json.dumps(body.get("messages") or [], ensure_ascii=False))
        cached_tok = int(in_tok * 0.5) if self._round > 0 else 0

        if self._pending_answer is not None:
            ans = self._pending_answer
            self._pending_answer = None
            return self._emit_final_answer(agent, ans, in_tok, cached_tok)

        if self._round == 0:
            self._base_item_count = len(agent.items)
            self._round += 1
            if self._module_redirect is not None:
                # Out-of-module strict intercept: inspect CATALOG.md layer 1 only, NEVER call qa_search.py!
                tool_calls = [
                    _bash_tool_call(
                        "call_offline_catalog_guard",
                        "head -n 60 CATALOG.md",
                        "对照馆藏目录第一层八模块职责表与平台覆盖矩阵核实问题归属",
                    )
                ]
            else:
                planned = plan_offline_queries_for_scopes(
                    self.data_dir, self.scopes, self.question
                )
                tool_calls = [
                    _bash_tool_call(f"call_offline_{idx}", cmd, desc)
                    for idx, (cmd, desc) in enumerate(planned, start=1)
                ]
            out_tok = approx_tokens(json.dumps(tool_calls, ensure_ascii=False))
            return {
                "output": {"role": "assistant", "content": "", "tool_calls": tool_calls},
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
        if self._module_redirect is not None:
            self._pending_answer = format_module_redirect_markdown(self._module_redirect)
            tc_write = [
                _bash_tool_call(
                    "call_offline_cites",
                    "cat > citations.json <<'EOF'\n[]\nEOF",
                    "跨模块拦截无代答引用，清空 citations.json",
                )
            ]
            out_tok = approx_tokens(json.dumps(tc_write, ensure_ascii=False))
            return {
                "output": {"role": "assistant", "content": "", "tool_calls": tc_write},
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

        outputs = self._collect_turn_tool_outputs(agent.items)
        sections, citations = self._extract_sections_and_citations(outputs)

        is_absurd = any(kw in self.question for kw in _ABSURD_REFUSAL_KEYWORDS)
        if not sections and self.web_search_enabled and not self._did_web_search and not is_absurd:
            self._did_web_search = True
            q_arg = json.dumps(self.question[:60], ensure_ascii=False)
            tc = [
                _bash_tool_call(
                    "call_offline_web_1",
                    f"python3 qa_search.py search {q_arg} --limit 4",
                    "馆藏文献未覆盖该问题，调用受控联网检索补充外部学术与技术资料",
                )
            ]
            out_tok = approx_tokens(json.dumps(tc, ensure_ascii=False))
            return {
                "output": {"role": "assistant", "content": "", "tool_calls": tc},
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

        if sections:
            answer = "\n\n".join(sections)
        else:
            locked_names = "、".join(s["display_name"] for s in self.scopes)
            prefix = "拒答：" if is_absurd else ""
            answer = (
                f"{prefix}当前所选领域的入库文献未涉及该内容：在「{locked_names}」馆藏文献中未检索到与"
                f"「{self.question}」直接相关的技术记载，无法凭空给出参数或结论。"
            )

        self._pending_answer = answer
        cites_json = json.dumps(citations, ensure_ascii=False, indent=2)
        write_cmd = f"cat > citations.json <<'EOF'\n{cites_json}\nEOF"
        tc_write = [_bash_tool_call("call_offline_cites", write_cmd, "写入本轮文献与网页出处 citations.json")]
        out_tok = approx_tokens(json.dumps(tc_write, ensure_ascii=False))
        return {
            "output": {"role": "assistant", "content": "", "tool_calls": tc_write},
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
