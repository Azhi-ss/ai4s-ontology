"""Thin adapter bridging vendored microsoft/FreeHand runtime to Ontology Workbench SSE API."""

from __future__ import annotations

import json
import os
import queue
import re
import shutil
import threading
import time
from pathlib import Path
from typing import Any, Callable, Iterator

from workbench.qa_engine.freehand_runtime import agent as fh_agent
from workbench.qa_engine.freehand_runtime import providers as fh_providers
from workbench.qa_engine.graph_tool import (
    GRAPH_TOOL_NAME,
    format_graph_call_summary,
    make_freehand_graph_tool_handler,
    ontology_graph_tool_spec,
    synthesize_graph_description,
)
from workbench.qa_engine.llm_config import RuntimeLlmConfig
from workbench.qa_engine.offline_bash import (
    approx_tokens,
    compute_turn_metrics,
    extract_cited_codes_with_hints,
    extract_turn_citations,
    format_evidence_ref,
    infer_refusal,
    load_bundle_citations,
    plan_offline_queries_for_scopes,
    sse_frame,
)
from workbench.qa_engine.sandbox import (
    build_strict_env,
    detect_sandbox_status,
    make_freehand_bash_wrapper,
)
from workbench.qa_engine.sessions import (
    create_session,
    get_session_dir,
    list_session_draft_files,
    lock_session_scope,
    save_session_turn,
)

VENDORED_PROMPT_PATH = Path(__file__).resolve().parent / "freehand_runtime" / "prompt.md"
_EXIT_TAIL_RE = re.compile(r"\n?\[exit (-?\d+), ([\d.]+)s\]\s*$")
_TIMEOUT_TAIL_RE = re.compile(r"\n?\[killed after \d+s timeout\]\s*$")
_SENTINEL = object()


def build_scopes_context_block(scopes: list[dict[str, str]]) -> str:
    """First-message <context> block listing session-locked scopes (<=180 words)."""
    norm: list[dict[str, str]] = []
    for s in scopes:
        did = str(s.get("domain_id") or "").strip()
        if not did:
            continue
        ver = str(s.get("version") or "").strip()
        dname = str(s.get("display_name") or s.get("domain_name") or did).strip()
        norm.append({"domain_id": did, "version": ver, "display_name": dname})
    if not norm:
        return ""

    scope_lines = "\n".join(
        f"- {s['display_name']} (domain={s['domain_id']}, version={s['version']})"
        for s in norm
    )
    if len(norm) > 1:
        cite_rule = (
            "Stay strictly within locked scopes (unselected graphs are sandbox-blocked). "
            "Label each finding with graph name/version, citing `[code @ version | 出处/DOI]` "
            "(and `[名称 · code]`) plus `[文献: source_id @ domain | location]` for paper passages. "
            "If absent from all locked scopes, reply「当前本体版本未收录」."
        )
    else:
        cite_rule = (
            "Stay strictly within the locked scope (unselected graphs are sandbox-blocked). "
            "Cite ontology claims as `[code @ version | 出处/DOI]` (and `[名称 · code]`), "
            "and fulltext passages as `[文献: source_id @ domain | location]`. "
            "If absent, reply「当前本体版本未收录」."
        )

    return (
        "<context>\n"
        "<environment>\n"
        "Locked ontology scopes:\n"
        f"{scope_lines}\n"
        "$ONTOLOGY_DATA_DIR (read-only): registry.json, domains/<id>/{literature-manifest.json,parsed/*.md,evidence-annotations/<ver>.json,releases/<ver>/{bundle.json,ontology.json,domain-rules.txt}}.\n"
        "cwd is your writable session workspace (notes.md, candidate draft JSONs, transcript.json).\n"
        "</environment>\n"
        "<project_instructions>\n"
        "Primary tool: `ontology_graph` (in-memory; `inspect`/`search`/`paths`/`papers`/`paper`/`samples`/`gaps`/`rules` or `queries` batching).\n"
        "CLI via `bash`: `python -m workbench.cli` `query domains`, `query search`, `query detail`, `query paths`, `query papers`, `query paper`, `query samples`, `query gaps`, `query rules` `--domain <id> --version <ver>`.\n"
        "原文检索与引文诚实硬约束：面向领域工程师作答——涉及具体工艺细节、参数机理或论文依据时，先查本体定位`source_id`再用`ontology_graph`(`paper`/`papers`)或`query paper`精读`parsed/*.md`章节段落并标注`location`（章节`¶n`或`物理第N页 ¶n`）与`[文献: source_id @ domain | location]`；严禁脱离本体与正式计入文献（`included`）凭预训练知识编造；只有来自正式计入论文`parsed/*.md`的逐字原句或`quote_kind=\"verbatim_quote\"`的锚点才允许加双引号（\"...\"或“...”）作为原文引句，对于`quote_kind=\"source_summary\"`（如钢铁0.4中文概括或环评摘要）必须明确说明为「来源摘要/归纳」，严禁加引号伪装成论文原话，更严禁把中文摘要翻译伪造成英文引号原句！除非用户追问本体建模或缺口治理，否则绝不在回答中出现TBox/ABox、`asserted_relations`、`owners`、`stages`、`seed_demo`等内部术语。\n"
        f"{cite_rule}\n"
        "</project_instructions>\n"
        "</context>\n\n"
    )


def build_domain_context_block(
    domain_id: str, domain_name: str, version: str
) -> str:
    """Single-domain wrapper around build_scopes_context_block (<=150 words)."""
    return build_scopes_context_block(
        [{"domain_id": domain_id, "display_name": domain_name, "version": version}]
    )


def _resolve_pricing_per_token(runtime_llm: RuntimeLlmConfig) -> dict[str, float] | None:
    """Resolve per-token pricing for FreeHand accounting without modifying vendored tables."""
    bm = fh_agent.base_model(runtime_llm.model)
    builtin = fh_agent.PRICING.get(bm)
    if builtin is None:
        prefix_matches = [k for k in fh_agent.PRICING if bm.startswith(k)]
        if prefix_matches:
            builtin = fh_agent.PRICING[max(prefix_matches, key=len)]

    if runtime_llm.pricing_known:
        inp = float(runtime_llm.input_cost_per_1m or 0.0) / 1e6
        out = float(runtime_llm.output_cost_per_1m or 0.0) / 1e6
        if builtin and float(builtin.get("input") or 0.0) > 0:
            cache_ratio = float(builtin.get("cached_input", 0.0)) / float(builtin["input"])
            cached = inp * cache_ratio
        else:
            cached = inp * 0.1
        return {
            "input": inp,
            "cached_input": cached,
            "cache_write": inp,
            "output": out,
        }

    if builtin is not None and bm not in fh_agent.PRICING:
        return {
            "input": float(builtin["input"]),
            "cached_input": float(builtin.get("cached_input", builtin["input"])),
            "cache_write": float(builtin.get("cache_write", builtin["input"])),
            "output": float(builtin["output"]),
        }
    return None


def build_freehand_config(
    *,
    data_dir: Path,
    repo_root: Path,
    session_dir: Path,
    runtime_llm: RuntimeLlmConfig,
    allowed_scopes: list[dict[str, str]] | None = None,
    max_turns: int = 24,
    max_cost_usd: float = 1.0,
) -> dict[str, Any]:
    """Build FreeHand config.json payload (NEVER contains any API key or secret)."""
    strict_env = build_strict_env(
        data_dir, repo_root, session_dir, allowed_scopes=allowed_scopes
    )
    effort_env = (os.environ.get("ONTOLOGY_LLM_REASONING_EFFORT") or "").strip()
    reasoning_effort: str | None = effort_env if effort_env else "medium"
    if reasoning_effort.lower() in {"none", "null", "off"}:
        reasoning_effort = None

    return {
        "model": runtime_llm.model,
        "api_base": runtime_llm.base_url or "",
        "provider": fh_providers.CHAT,
        "api_key_env": "ONTOLOGY_LLM_API_KEY",
        "auth": "api_key" if runtime_llm.online else "none",
        "stream": True,
        "prompt_cache_key": True,
        "reasoning_effort": reasoning_effort,
        "parallel_tool_calls": True,
        "keep_reasoning_items": True,
        "compaction": {
            "enabled": True,
            "threshold_tokens": None,
            "reserve_tokens": 0,
            "keep_recent_tokens": 20000,
        },
        "workdir": str(session_dir.resolve()),
        "bash_timeout_s": 30,
        "tool_output_max_chars": 40000,
        "status_line": True,
        "max_turns": max_turns,
        "max_cost_usd": max_cost_usd,
        "pricing_per_token": _resolve_pricing_per_token(runtime_llm),
        "context_window": runtime_llm.context_window,
        "shell_environment_policy": {
            "inherit": "none",
            "ignore_default_excludes": False,
            "set": strict_env,
        },
        "send_reasoning": "auto",
        "retry_budget_s": 15.0,
        "request_max_retries": 2,
        "stream_max_retries": 2,
        "unbounded_connection_retries": False,
    }


def prepare_freehand_agent(
    *,
    data_dir: Path,
    repo_root: Path,
    session_dir: Path,
    runtime_llm: RuntimeLlmConfig,
    allowed_scopes: list[dict[str, str]] | None = None,
    corpus_dir: Path | None = None,
    provider_override: Any | None = None,
    on_graph_complete: Callable[[int, int], None] | None = None,
    max_turns: int = 24,
    max_cost_usd: float = 1.0,
) -> fh_agent.Agent:
    """Initialize a vendored FreeHand Agent bound to the session dir and strict OS sandbox."""
    session_dir.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(VENDORED_PROMPT_PATH, session_dir / "prompt.md")
    cfg = build_freehand_config(
        data_dir=data_dir,
        repo_root=repo_root,
        session_dir=session_dir,
        runtime_llm=runtime_llm,
        allowed_scopes=allowed_scopes,
        max_turns=max_turns,
        max_cost_usd=max_cost_usd,
    )
    (session_dir / "config.json").write_text(
        json.dumps(cfg, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    agent = fh_agent.Agent(root=session_dir)
    agent.log_to_stderr = False
    agent.start()
    agent.bash_argv_wrapper = make_freehand_bash_wrapper(
        data_dir=data_dir,
        repo_root=repo_root,
        session_dir=session_dir,
        trace_dir=agent.trace.dir,
        allowed_scopes=allowed_scopes,
        corpus_dir=corpus_dir,
    )
    agent.extra_tools = [ontology_graph_tool_spec()]
    agent.tool_handlers[GRAPH_TOOL_NAME] = make_freehand_graph_tool_handler(
        agent=agent,
        data_dir=data_dir,
        allowed_scopes=allowed_scopes,
        on_complete=on_graph_complete,
    )

    # Keep API key strictly in backend process memory — never write it to files or child env.
    if runtime_llm.online and runtime_llm.api_key:
        secret_key = runtime_llm.api_key
        agent.credentials = lambda force_refresh=False: (secret_key, "api_key")  # type: ignore[method-assign]
    else:
        agent.credentials = lambda force_refresh=False: (None, "none")  # type: ignore[method-assign]

    if provider_override is not None:
        agent.provider = provider_override
    return agent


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


def stream_freehand_agent_chat(
    *,
    data_dir: Path,
    repo_root: Path,
    corpus_dir: Path | None = None,
    domain_id: str = "",
    domain_name: str = "",
    version: str = "",
    scopes: list[dict[str, str]] | None = None,
    messages: list[dict[str, str]],
    runtime_llm: RuntimeLlmConfig,
    session_id: str | None = None,
    provider_override: Any | None = None,
) -> Iterator[str]:
    """Stream a user turn through vendored FreeHand Agent inside mandatory OS sandbox."""
    started = time.monotonic()

    effective_scopes: list[dict[str, str]] = []
    if scopes:
        for sc in scopes:
            did = str(sc.get("domain_id") or "").strip()
            if not did:
                continue
            effective_scopes.append(
                {
                    "domain_id": did,
                    "version": str(sc.get("version") or "").strip(),
                    "display_name": str(
                        sc.get("display_name") or sc.get("domain_name") or did
                    ).strip(),
                }
            )
    if not effective_scopes and domain_id:
        effective_scopes = [
            {
                "domain_id": domain_id,
                "version": version,
                "display_name": domain_name or domain_id,
            }
        ]

    if not effective_scopes:
        err_msg = "请至少锁定一个本体图谱范围后再发起问答（fail-closed）。"
        yield sse_frame("delta", {"text": err_msg})
        yield sse_frame("citations", {"citations": [], "draft_files": []})
        yield sse_frame(
            "done",
            {
                "session_id": session_id or "",
                "scopes": [],
                "scope_locked": True,
                "mode": "scope_empty_refused",
                "refused": True,
                "model": runtime_llm.model,
            },
        )
        return

    persisted_scopes = [
        {"domain_id": s["domain_id"], "version": s["version"]} for s in effective_scopes
    ]
    primary = effective_scopes[0]
    primary_domain_id = primary["domain_id"]
    primary_domain_name = primary["display_name"]
    primary_version = primary["version"]

    session_info = create_session(
        data_dir,
        scopes=persisted_scopes,
        session_id=session_id,
    )
    sid = str(session_info["session_id"])
    sdir = get_session_dir(data_dir, sid)
    sandbox_status = detect_sandbox_status()

    user_text = ""
    for msg in reversed(messages):
        if msg.get("role") == "user" and (msg.get("content") or "").strip():
            user_text = str(msg["content"]).strip()
            break

    if sandbox_status.available:
        lock_session_scope(data_dir, sid, scopes=persisted_scopes)

    yield sse_frame(
        "meta",
        {
            "session_id": sid,
            "domain_id": primary_domain_id,
            "domain_name": primary_domain_name,
            "version": primary_version,
            "scopes": persisted_scopes,
            "scope_locked": bool(sandbox_status.available or session_info.get("scope_locked")),
            "online": runtime_llm.online,
            "model": runtime_llm.model,
            "sandbox": sandbox_status.to_dict(),
        },
    )

    if not sandbox_status.available:
        err_msg = "当前运行环境无可用系统沙箱（Seatbelt/Docker），已拒绝执行不安全的宿主 shell。"
        yield sse_frame("delta", {"text": err_msg})
        metrics = compute_turn_metrics(
            tokens_in=0,
            tokens_out=approx_tokens(err_msg),
            context_tokens=approx_tokens(err_msg),
            runtime_llm=runtime_llm,
            elapsed_sec=time.monotonic() - started,
            bash_calls=0,
        )
        yield sse_frame("citations", {"citations": [], "draft_files": []})
        yield sse_frame("metrics", metrics)
        yield sse_frame(
            "done",
            {
                "session_id": sid,
                "scopes": persisted_scopes,
                "scope_locked": True,
                "mode": "sandbox_unavailable",
                "refused": True,
                "model": runtime_llm.model,
            },
        )
        return

    is_offline = (
        provider_override is None
        and (not runtime_llm.online or not runtime_llm.base_url or not runtime_llm.api_key)
    )
    effective_provider = provider_override
    if is_offline:
        effective_provider = ScriptedOfflineChatProvider(
            data_dir=data_dir,
            scopes=effective_scopes,
            question=user_text,
        )

    last_tool_hook: dict[str, tuple[int, int] | None] = {"last": None}

    def _on_post_bash(cmd: str, rc: int, dur: float) -> None:
        last_tool_hook["last"] = (int(rc), int(round(dur * 1000)))

    def _on_graph_complete(rc: int, dur_ms: int) -> None:
        last_tool_hook["last"] = (int(rc), int(dur_ms))

    agent = prepare_freehand_agent(
        data_dir=data_dir,
        repo_root=repo_root,
        session_dir=sdir,
        runtime_llm=runtime_llm,
        allowed_scopes=persisted_scopes,
        corpus_dir=corpus_dir,
        provider_override=effective_provider,
        on_graph_complete=_on_graph_complete,
    )

    # First turn of session carries locked graph scopes & CLI instructions in a <context> block.
    if not agent.items:
        submit_text = build_scopes_context_block(effective_scopes) + user_text
    else:
        submit_text = user_text

    before_meta = dict(agent.meta)
    ev_queue: queue.Queue[str | object] = queue.Queue()
    tool_steps: list[dict[str, Any]] = []
    trace_outputs: list[str] = []
    emitted_chunks: list[str] = []
    active_tool: dict[str, Any] = {}
    tool_counter = 0

    def _on_observe(kind: str, data: dict[str, Any]) -> None:
        nonlocal tool_counter
        if kind == "stream":
            ev_name = data.get("event")
            ev_data = data.get("data") or {}
            if ev_name == "response.output_text.delta":
                piece = ev_data.get("delta")
                if isinstance(piece, str) and piece:
                    emitted_chunks.append(piece)
                    ev_queue.put(sse_frame("delta", {"text": piece}))
        elif kind == "tool_start":
            tool_counter += 1
            args = data.get("args") if isinstance(data.get("args"), dict) else {}
            tool_name = str(data.get("name") or "bash")
            call_id = f"{tool_name}_{agent.meta.get('turn', 0)}_{tool_counter}"
            cmd = (
                str(args.get("command") or "")
                if tool_name == "bash"
                else format_graph_call_summary(args)
            )
            desc = (
                synthesize_graph_description(args)
                if tool_name == GRAPH_TOOL_NAME
                else str(args.get("description") or "")
            )
            last_tool_hook["last"] = None
            active_tool["id"] = call_id
            active_tool["t0"] = time.monotonic()
            active_tool["tool"] = tool_name
            active_tool["command"] = cmd
            active_tool["description"] = desc
            ev_queue.put(
                sse_frame(
                    "tool_start",
                    {
                        "id": call_id,
                        "tool": tool_name,
                        "command": cmd,
                        "description": desc,
                    },
                )
            )
        elif kind == "tool_end":
            args = data.get("args") if isinstance(data.get("args"), dict) else {}
            result_text = str(data.get("result") or "")
            tool_name = str(data.get("name") or active_tool.get("tool") or "bash")
            call_id = str(
                active_tool.get("id") or f"{tool_name}_{agent.meta.get('turn', 0)}_{tool_counter}"
            )
            fallback_ms = int(
                round((time.monotonic() - float(active_tool.get("t0") or time.monotonic())) * 1000)
            )
            rc, dur_ms, truncated = _parse_tool_meta(
                result_text, last_tool_hook["last"], fallback_ms
            )
            last_tool_hook["last"] = None
            cmd_summary = (
                str(args.get("command") or active_tool.get("command") or "")
                if tool_name == "bash"
                else str(active_tool.get("command") or format_graph_call_summary(args))
            )
            step_rec = {
                "id": call_id,
                "tool": tool_name,
                "command": cmd_summary,
                "description": str(args.get("description") or active_tool.get("description") or ""),
                "status": "done",
                "exit_code": rc,
                "output": result_text,
                "truncated": truncated,
                "duration_ms": dur_ms,
                "duration": round(dur_ms / 1000.0, 3),
            }
            tool_steps.append(step_rec)
            trace_outputs.append(result_text)
            ev_queue.put(
                sse_frame("tool_end", {k: v for k, v in step_rec.items() if k != "status"})
            )

    agent.post_bash_hook = _on_post_bash
    agent.observer = _on_observe

    result_box: dict[str, Any] = {"status": "error", "summary": "", "error": None}

    def _run_agent() -> None:
        try:
            st, summary = agent.submit(submit_text)
            result_box["status"] = st
            result_box["summary"] = summary
        except fh_agent.Cancelled:
            result_box["status"] = "cancelled"
            result_box["summary"] = ""
        except Exception as exc:  # noqa: BLE001
            result_box["status"] = "error"
            result_box["summary"] = str(exc)
            result_box["error"] = exc
        finally:
            ev_queue.put(_SENTINEL)

    worker = threading.Thread(target=_run_agent, name=f"freehand-{sid}", daemon=True)
    worker.start()

    try:
        while True:
            item = ev_queue.get()
            if item is _SENTINEL:
                break
            yield str(item)
    finally:
        if worker.is_alive():
            agent.cancel()
            worker.join(timeout=3.0)

    status = str(result_box.get("status") or "error")
    summary = str(result_box.get("summary") or "")
    emitted_delta = bool(emitted_chunks)
    interrupted_midstream = False

    if status in ("replied", "done"):
        if not emitted_delta and summary:
            for i in range(0, len(summary), 24):
                piece = summary[i : i + 24]
                emitted_chunks.append(piece)
                yield sse_frame("delta", {"text": piece})
            emitted_delta = True
    elif status == "error":
        if emitted_delta:
            interrupted_midstream = True
            notice = "\n\n[流式连接中断，已保留已生成内容]"
            emitted_chunks.append(notice)
            yield sse_frame("delta", {"text": notice})
        else:
            err_text = f"在线模型调用失败：{summary}" if summary else "在线模型调用失败。"
            emitted_chunks.append(err_text)
            yield sse_frame("delta", {"text": err_text})
    elif status.startswith("stopped_") or status == "context_full":
        stop_note = f"\n\n[运行终止：{summary}]" if emitted_delta else f"运行终止：{summary}"
        emitted_chunks.append(stop_note)
        yield sse_frame("delta", {"text": stop_note})

    answer_text = "".join(emitted_chunks).strip() or summary.strip()

    tokens_in = int(agent.meta.get("input_tokens", 0)) - int(before_meta.get("input_tokens", 0))
    tokens_out = int(agent.meta.get("output_tokens", 0)) - int(before_meta.get("output_tokens", 0))
    cached_tokens = int(agent.meta.get("cached_tokens", 0)) - int(
        before_meta.get("cached_tokens", 0)
    )
    reasoning_tokens = int(agent.meta.get("reasoning_tokens", 0)) - int(
        before_meta.get("reasoning_tokens", 0)
    )
    bash_calls = int(agent.meta.get("bash_calls", 0)) - int(before_meta.get("bash_calls", 0))
    graph_calls = int(agent.meta.get("graph_calls", 0)) - int(before_meta.get("graph_calls", 0))
    model_calls = int(agent.meta.get("model_calls", 0)) - int(before_meta.get("model_calls", 0))
    context_tokens = int(agent.meta.get("last_context_tokens") or 0)
    turn_num = int(agent.meta.get("turn") or 0)

    if tokens_in == 0:
        tokens_in = approx_tokens(submit_text)
    if tokens_out == 0:
        tokens_out = approx_tokens(answer_text)
    if context_tokens == 0:
        context_tokens = tokens_in + tokens_out

    cost_known = bool(agent.meta.get("cost_known", True))
    cost_delta: float | None = (
        round(
            max(
                0.0,
                float(agent.meta.get("cost_usd", 0.0)) - float(before_meta.get("cost_usd", 0.0)),
            ),
            6,
        )
        if cost_known and not is_offline
        else None
    )

    citations = extract_turn_citations(
        data_dir,
        answer_text,
        trace_outputs,
        primary_domain_id,
        scopes=persisted_scopes,
        corpus_dir=corpus_dir,
    )
    refused = infer_refusal(answer_text, citations) or (
        status == "error" and not interrupted_midstream
    )
    if refused and not citations:
        citations = []

    draft_files = list_session_draft_files(sdir)
    step_bash_count = sum(1 for s in tool_steps if s.get("tool") == "bash")
    step_graph_count = sum(1 for s in tool_steps if s.get("tool") == GRAPH_TOOL_NAME)
    metrics = compute_turn_metrics(
        tokens_in=tokens_in,
        tokens_out=tokens_out,
        context_tokens=context_tokens,
        runtime_llm=runtime_llm,
        elapsed_sec=time.monotonic() - started,
        bash_calls=bash_calls or step_bash_count,
        graph_calls=graph_calls or step_graph_count,
        cached_tokens=cached_tokens,
        reasoning_tokens=reasoning_tokens,
        turn=turn_num,
        model_calls=model_calls,
        cost_usd=cost_delta,
    )

    if is_offline:
        mode_name = "offline_bash_sandbox"
    elif interrupted_midstream:
        mode_name = "online_freehand_bash_interrupted"
    elif status == "error":
        mode_name = "online_freehand_bash_error"
    else:
        mode_name = "online_freehand_bash"

    save_session_turn(
        data_dir,
        sid,
        scopes=persisted_scopes,
        user_text=user_text,
        assistant_record={
            "id": f"a_{int(time.time() * 1000)}",
            "content": answer_text,
            "tools": tool_steps,
            "citations": citations,
            "metrics": metrics,
            "refused": refused,
            "mode": mode_name,
            "model": runtime_llm.model,
            "draft_files": draft_files,
        },
        context_used_pct=metrics["context_used_pct"],
    )
    yield sse_frame("citations", {"citations": citations, "draft_files": draft_files})
    yield sse_frame("metrics", metrics)
    yield sse_frame(
        "done",
        {
            "session_id": sid,
            "scopes": persisted_scopes,
            "scope_locked": True,
            "mode": mode_name,
            "refused": refused,
            "model": runtime_llm.model,
        },
    )
