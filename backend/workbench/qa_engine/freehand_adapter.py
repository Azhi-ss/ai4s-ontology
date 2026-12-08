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
from typing import Any, Iterator

from workbench.qa_engine.freehand_runtime import agent as fh_agent
from workbench.qa_engine.freehand_runtime import providers as fh_providers
from workbench.qa_engine.llm_config import RuntimeLlmConfig
from workbench.qa_engine.offline_bash import (
    approx_tokens,
    compute_turn_metrics,
    extract_cited_codes,
    format_evidence_ref,
    infer_refusal,
    load_bundle_citations,
    plan_offline_queries,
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
    save_session_turn,
)

VENDORED_PROMPT_PATH = Path(__file__).resolve().parent / "freehand_runtime" / "prompt.md"
_EXIT_TAIL_RE = re.compile(r"\n?\[exit (-?\d+), ([\d.]+)s\]\s*$")
_TIMEOUT_TAIL_RE = re.compile(r"\n?\[killed after \d+s timeout\]\s*$")
_SENTINEL = object()


def build_domain_context_block(
    domain_id: str, domain_name: str, version: str
) -> str:
    """First-message <context> block (FreeHand AGENTS.md convention, <=150 words)."""
    return (
        "<context>\n"
        "<environment>\n"
        f"Active domain: {domain_name} (id={domain_id}, release={version}).\n"
        "$ONTOLOGY_DATA_DIR (read-only): registry.json, domains/<id>/{domain.json,stage-mapping.json,"
        "maturity.json,history-audits/,releases/<ver>/{bundle.json,ontology.json,domain-rules.txt}}.\n"
        "cwd is your writable session workspace (notes.md, candidate draft JSONs).\n"
        "</environment>\n"
        "<project_instructions>\n"
        "Read-only CLI helpers (prefer these over raw JSON scans):\n"
        "- `python -m workbench.cli query domains`\n"
        "- `python -m workbench.cli query search --domain <id> --q <kw>`\n"
        "- `python -m workbench.cli query detail --domain <id> --term <name_or_code>`\n"
        "- `python -m workbench.cli query paths --domain <id> --start <term> [--target <term>] [--max-hops 6]`\n"
        "- `python -m workbench.cli query samples --domain <id> [--q <kw>]`\n"
        "- `python -m workbench.cli query gaps --domain <id>`\n"
        "- `python -m workbench.cli query rules --domain <id>`\n"
        "Cross-domain inspection is welcome. Cite every ontology claim as `[code @ version | 出处/DOI]` "
        "(and `[名称 · code]`). If not recorded in the ontology, reply「当前本体版本未收录」instead of guessing.\n"
        "</project_instructions>\n"
        "</context>\n\n"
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
    max_turns: int = 24,
    max_cost_usd: float = 1.0,
) -> dict[str, Any]:
    """Build FreeHand config.json payload (NEVER contains any API key or secret)."""
    strict_env = build_strict_env(data_dir, repo_root, session_dir)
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
    provider_override: Any | None = None,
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


def _parse_tool_meta(result_text: str, hook_info: tuple[int, int] | None, fallback_ms: int) -> tuple[int, int, bool]:
    truncated = ("chars truncated" in result_text) or ("bytes omitted" in result_text)
    if hook_info is not None:
        return hook_info[0], hook_info[1], truncated
    m = _EXIT_TAIL_RE.search(result_text)
    if m:
        return int(m.group(1)), int(round(float(m.group(2)) * 1000)), truncated
    if _TIMEOUT_TAIL_RE.search(result_text):
        return 124, fallback_ms, True
    return 1 if "failed (" in result_text or "invalid argument" in result_text else 0, fallback_ms, truncated


class ScriptedOfflineChatProvider(fh_providers.Chat):
    """Scripted Chat provider for offline/test runs (exercises full FreeHand + sandbox loop without API calls)."""

    def __init__(
        self,
        *,
        data_dir: Path,
        domain_id: str,
        domain_name: str,
        version: str,
        question: str,
    ) -> None:
        self.data_dir = data_dir
        self.domain_id = domain_id
        self.domain_name = domain_name
        self.version = version
        self.question = question.strip()
        self._round = 0
        self._checked_siblings = False
        self._base_item_count = 0

    def _collect_turn_tool_outputs(self, items: list[dict[str, Any]]) -> list[str]:
        return [
            str(it.get("content") or "")
            for it in items[self._base_item_count :]
            if it.get("role") == "tool"
        ]

    def _extract_sections(self, outputs: list[str]) -> list[str]:
        sections: list[str] = []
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
            dom_tag = f" ({dom})" if dom != self.domain_id else ""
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
                        f"**模式层允许关系路径（本体约束，不是事实，{p0['hops']} 跳）：**"
                        if p0.get("layer") == "schema_constraint"
                        else f"**已收录关联路径（{p0['hops']} 跳）：**"
                    )
                    sections.append(f"{heading}\n{chain}")
                for s0 in sample_rows[:2]:
                    ref_parts = [p for p in (s0.get("doi"), s0.get("location")) if p]
                    ref_tag = f"（{' / '.join(ref_parts)}）" if ref_parts else ""
                    sections.append(
                        f"**文献样例（{s0.get('note') or '文献样例，不是本体断言'}）{ref_tag}：**\n{s0.get('summary') or ''}"
                    )
                for sc in schema_rows[:2]:
                    chain = " → ".join(
                        f"[{n['name']} · {n['code']}]" for n in sc.get("nodes", [])
                    )
                    sections.append(
                        f"**模式层允许关系路径（本体约束，不是事实，{sc['hops']} 跳）：**\n{chain}"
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
                        "**模式层允许关系（本体约束，不是事实）：**\n" + "\n".join(rel_lines)
                    )
            elif parsed.get("found"):
                ev = (parsed.get("evidence") or [{}])[0]
                ref = format_evidence_ref(ev, parsed.get("source_note") or "")
                if ref:
                    sections.append(
                        f"- **[{parsed['name']} · {parsed['code']}]**{dom_tag}："
                        f"{parsed.get('definition') or '已受控词项'} [{parsed['code']} @ {ver} | {ref}]"
                    )
            elif parsed.get("hits"):
                for h in parsed["hits"][:3]:
                    ev_l = h.get("evidence") or []
                    ref = format_evidence_ref(ev_l[0] if ev_l else {}, h.get("source_note") or "")
                    if ref:
                        sections.append(
                            f"- **[{h['name']} · {h['code']}]**{dom_tag}："
                            f"{h.get('definition') or '已受控词项'} [{h['code']} @ {ver} | {ref}]"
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
            planned = plan_offline_queries(
                self.data_dir, self.domain_id, self.version, self.question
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

        if not sections and not self._checked_siblings and (self.data_dir / "domains").is_dir():
            self._checked_siblings = True
            search_arg = json.dumps(self.question[:32], ensure_ascii=False)
            sib_calls: list[dict[str, Any]] = []
            for idx, sib in enumerate(sorted((self.data_dir / "domains").iterdir()), start=1):
                if not sib.is_dir() or sib.name == self.domain_id or not (sib / "domain.json").is_file():
                    continue
                cmd = f"python -m workbench.cli query search --domain {sib.name} --q {search_arg}"
                sib_calls.append(
                    {
                        "id": f"call_offline_sib_{idx}",
                        "type": "function",
                        "function": {
                            "name": "bash",
                            "arguments": json.dumps(
                                {"command": cmd, "description": f"跨领域检索 {sib.name} 本体词项"},
                                ensure_ascii=False,
                            ),
                        },
                    }
                )
            if sib_calls:
                msg = {"role": "assistant", "content": "", "tool_calls": sib_calls}
                out_tok = approx_tokens(json.dumps(sib_calls, ensure_ascii=False))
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

        if sections:
            answer = "\n\n".join(sections)
        else:
            answer = (
                f"当前本体版本未收录：在 `{self.domain_name} ({self.domain_id} @ {self.version})` "
                f"及各注册领域中未检索到与「{self.question}」匹配且带有效文献/来源依据的受控词项。"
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
    domain_id: str,
    domain_name: str,
    version: str,
    messages: list[dict[str, str]],
    runtime_llm: RuntimeLlmConfig,
    session_id: str | None = None,
    provider_override: Any | None = None,
) -> Iterator[str]:
    """Stream a user turn through vendored FreeHand Agent inside mandatory OS sandbox."""
    started = time.monotonic()
    session_info = create_session(
        data_dir, domain_id=domain_id, version=version, session_id=session_id
    )
    sid = str(session_info["session_id"])
    sdir = get_session_dir(data_dir, sid)
    sandbox_status = detect_sandbox_status()

    user_text = ""
    for msg in reversed(messages):
        if msg.get("role") == "user" and (msg.get("content") or "").strip():
            user_text = str(msg["content"]).strip()
            break

    yield sse_frame(
        "meta",
        {
            "session_id": sid,
            "domain_id": domain_id,
            "domain_name": domain_name,
            "version": version,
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
            domain_id=domain_id,
            domain_name=domain_name,
            version=version,
            question=user_text,
        )

    agent = prepare_freehand_agent(
        data_dir=data_dir,
        repo_root=repo_root,
        session_dir=sdir,
        runtime_llm=runtime_llm,
        provider_override=effective_provider,
    )

    # First turn of session carries domain instructions in a FreeHand-style <context> block.
    if not agent.items:
        submit_text = build_domain_context_block(domain_id, domain_name, version) + user_text
    else:
        submit_text = user_text

    before_meta = dict(agent.meta)
    ev_queue: queue.Queue[str | object] = queue.Queue()
    tool_steps: list[dict[str, Any]] = []
    trace_outputs: list[str] = []
    emitted_chunks: list[str] = []
    active_tool: dict[str, Any] = {}
    last_bash_hook: dict[str, tuple[int, int] | None] = {"last": None}
    tool_counter = 0

    def _on_post_bash(cmd: str, rc: int, dur: float) -> None:
        last_bash_hook["last"] = (int(rc), int(round(dur * 1000)))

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
            call_id = f"bash_{agent.meta.get('turn', 0)}_{tool_counter}"
            cmd = str(args.get("command") or "")
            desc = str(args.get("description") or "")
            tool_name = str(data.get("name") or "bash")
            last_bash_hook["last"] = None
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
            call_id = str(active_tool.get("id") or f"bash_{agent.meta.get('turn', 0)}_{tool_counter}")
            fallback_ms = int(round((time.monotonic() - float(active_tool.get("t0") or time.monotonic())) * 1000))
            rc, dur_ms, truncated = _parse_tool_meta(result_text, last_bash_hook["last"], fallback_ms)
            last_bash_hook["last"] = None
            step_rec = {
                "id": call_id,
                "tool": str(data.get("name") or active_tool.get("tool") or "bash"),
                "command": str(args.get("command") or active_tool.get("command") or ""),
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
            ev_queue.put(sse_frame("tool_end", {k: v for k, v in step_rec.items() if k != "status"}))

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
    cached_tokens = int(agent.meta.get("cached_tokens", 0)) - int(before_meta.get("cached_tokens", 0))
    reasoning_tokens = int(agent.meta.get("reasoning_tokens", 0)) - int(before_meta.get("reasoning_tokens", 0))
    bash_calls = int(agent.meta.get("bash_calls", 0)) - int(before_meta.get("bash_calls", 0))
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
            max(0.0, float(agent.meta.get("cost_usd", 0.0)) - float(before_meta.get("cost_usd", 0.0))),
            6,
        )
        if cost_known and not is_offline
        else None
    )

    citations = load_bundle_citations(
        data_dir, extract_cited_codes(answer_text, trace_outputs), domain_id
    )
    refused = infer_refusal(answer_text, citations) or (status == "error" and not interrupted_midstream)
    if refused and not citations:
        citations = []

    draft_files = list_session_draft_files(sdir)
    metrics = compute_turn_metrics(
        tokens_in=tokens_in,
        tokens_out=tokens_out,
        context_tokens=context_tokens,
        runtime_llm=runtime_llm,
        elapsed_sec=time.monotonic() - started,
        bash_calls=bash_calls or len(tool_steps),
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
        domain_id=domain_id,
        version=version,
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
            "mode": mode_name,
            "refused": refused,
            "model": runtime_llm.model,
        },
    )
