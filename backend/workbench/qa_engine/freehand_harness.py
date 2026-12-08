"""Minimal FreeHand single-bash tool harness running strictly inside OS sandbox."""

from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any, Iterator

import httpx

from workbench.meta_schema.models import OntologyBundle
from workbench.qa_engine.graph_explorer import (
    _iter_terms,
    _resolve_evidence_list,
    resolve_term_code,
    search_tbox,
)
from workbench.qa_engine.llm_config import RuntimeLlmConfig
from workbench.qa_engine.sandbox import detect_sandbox_status, run_sandboxed_bash
from workbench.qa_engine.sessions import (
    create_session,
    get_session_dir,
    list_session_draft_files,
    read_session_meta,
    read_transcript,
    save_session_turn,
)

MAX_REACT_STEPS = 24
_REFUSAL_WORDS = (
    "拒答",
    "未收录",
    "未检索到",
    "没有找到",
    "缺乏证据",
    "证据不足",
    "无法回答",
    "无据",
)
_CITE_CODE_RE = re.compile(
    r"\[([A-Za-z0-9_:-]+)\s@\s[^\]]+\]|\[[^\]|@]+?\s·\s([A-Za-z0-9_:-]+)\]"
)
_BASH_TOOL = [
    {
        "type": "function",
        "function": {
            "name": "bash",
            "description": (
                "Run a shell command inside a network-disabled OS sandbox. "
                "$ONTOLOGY_DATA_DIR is mounted read-only; cwd is your private session workspace."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {
                        "type": "string",
                        "description": "Shell command executed by /bin/bash -c inside the sandbox.",
                    }
                },
                "required": ["command"],
            },
        },
    }
]


def _sse(event: str, payload: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"


def _approx_tokens(text: str) -> int:
    return max(1, len((text or "").encode("utf-8")) // 3)


def _compute_metrics(
    *,
    tokens_in: int,
    tokens_out: int,
    runtime_llm: RuntimeLlmConfig,
    elapsed_sec: float,
    bash_calls: int,
) -> dict[str, Any]:
    ctx_win = max(runtime_llm.context_window, 1024)
    used_pct = round(min(100.0, (tokens_in + tokens_out) * 100.0 / ctx_win), 2)
    cost: float | None = None
    if runtime_llm.pricing_known:
        cost = round(
            (tokens_in / 1_000_000.0) * float(runtime_llm.input_cost_per_1m or 0.0)
            + (tokens_out / 1_000_000.0) * float(runtime_llm.output_cost_per_1m or 0.0),
            6,
        )
    return {
        "tokens_in": tokens_in,
        "tokens_out": tokens_out,
        "context_used_pct": used_pct,
        "context_window": ctx_win,
        "elapsed_sec": round(elapsed_sec, 2),
        "bash_calls": bash_calls,
        "estimated_cost_usd": cost,
    }


def _build_system_prompt(
    domain_id: str,
    domain_name: str,
    version: str,
    last_context_pct: float,
) -> str:
    lines = [
        "You are an Ontology Workbench TBox research agent operating through a single `bash` tool inside a read-only OS sandbox.",
        f"Active focus domain: {domain_name} (id={domain_id}, release={version}); cross-domain inspection is welcome.",
        "Workspace layout:",
        "1. `$ONTOLOGY_DATA_DIR` (read-only): `registry.json`, `domains/<domain>/domain.json`, `stage-mapping.json`, `maturity.json`, `history-audits/`, and `domains/<domain>/releases/<ver>/` (`bundle.json`, `ontology.json`, `domain-rules.txt`).",
        "2. Read-only CLI helpers: run `python -m workbench.cli query domains`, `query search --domain <id> --q <kw>`, `query detail --domain <id> --term <name_or_code>`, `query paths --domain <id> --start <name_or_code> [--target <name_or_code>] [--max-hops 6]`, `query gaps --domain <id>`, `query rules --domain <id>`, or slice JSON directly via `jq` / `rg` / `head`.",
        "3. Your cwd is your writable session directory containing `./transcript.json` and `./notes.md`. You may compact `transcript.json` or maintain summaries in `notes.md`. If asked to propose an ontology update, only write a candidate draft JSON into `./` (never edit `$ONTOLOGY_DATA_DIR`).",
        "4. Grounding contract: cite every ontology claim with `[code @ version | source_id/DOI]` and `[名称 · code]`. When tools show no recorded evidence, explicitly refuse with `拒答：` or `当前本体版本未收录` instead of guessing from pretraining knowledge.",
    ]
    if last_context_pct >= 70.0:
        lines.append(
            f"提示：当前上下文已用 {last_context_pct:.1f}%，可自行通过 bash 压缩 ./transcript.json 或将要点写入 ./notes.md。"
        )
    return "\n".join(lines)


def _load_bundle_citations(data_dir: Path, codes: list[str], preferred_domain: str) -> list[dict[str, Any]]:
    if not codes:
        return []
    wanted = list(dict.fromkeys(codes))
    domains_dir = data_dir / "domains"
    if not domains_dir.is_dir():
        return []

    ordered_doms = sorted(
        [d for d in domains_dir.iterdir() if d.is_dir()],
        key=lambda d: (0 if d.name == preferred_domain else 1, d.name),
    )
    found: list[dict[str, Any]] = []
    seen: set[str] = set()

    for ddir in ordered_doms:
        dmeta_path = ddir / "domain.json"
        if not dmeta_path.is_file():
            continue
        try:
            head_ver = str(json.loads(dmeta_path.read_text(encoding="utf-8")).get("head_version") or "")
        except Exception:
            continue
        bpath = ddir / "releases" / head_ver / "bundle.json"
        if not bpath.is_file():
            continue
        try:
            bundle = OntologyBundle.model_validate_json(bpath.read_text(encoding="utf-8"))
        except Exception:
            continue
        doi_by_src = {s.id: s.doi for s in bundle.sources if s.doi}
        active_map = {t.code: (k, t) for k, t in _iter_terms(bundle, include_deprecated=False)}
        for code in wanted:
            if code in seen or code not in active_map:
                continue
            kind, term = active_map[code]
            if not term.evidence and not (term.source_note or "").strip():
                continue
            seen.add(code)
            ev_list = _resolve_evidence_list(term, doi_by_src)
            ev0 = ev_list[0] if ev_list else {}
            found.append(
                {
                    "code": term.code,
                    "name": term.name,
                    "kind": kind,
                    "domain_id": bundle.domain_id,
                    "version": bundle.version,
                    "definition": term.definition,
                    "source_id": ev0.get("source_id") or "",
                    "doi": ev0.get("doi"),
                    "location": ev0.get("location") or "",
                    "quote": ev0.get("quote") or "",
                    "source_note": term.source_note,
                }
            )
    return found


def _extract_codes_from_answer_and_traces(
    answer_text: str, trace_outputs: list[str]
) -> list[str]:
    codes: list[str] = []
    for m in _CITE_CODE_RE.finditer(answer_text or ""):
        code = (m.group(1) or m.group(2) or "").strip()
        if code and code not in codes:
            codes.append(code)
    if not codes:
        for blob in trace_outputs:
            for m in re.finditer(r'"code"\s*:\s*"([A-Za-z0-9_:-]+)"', blob):
                c = m.group(1)
                if c not in codes:
                    codes.append(c)
                if len(codes) >= 8:
                    break
    return codes[:12]


def _offline_bash_agent(
    *,
    data_dir: Path,
    repo_root: Path,
    session_dir: Path,
    session_id: str,
    domain_id: str,
    domain_name: str,
    version: str,
    question: str,
    runtime_llm: RuntimeLlmConfig,
    reason_prefix: str = "",
) -> Iterator[str]:
    """Scripted bash commands run inside OS sandbox producing identical SSE events."""
    started = time.monotonic()
    q_clean = (question or "").strip()
    bash_calls = 0
    tool_steps: list[dict[str, Any]] = []
    trace_outputs: list[str] = []

    def exec_bash(cmd: str) -> Iterator[tuple[dict[str, Any], str]]:
        nonlocal bash_calls
        bash_calls += 1
        call_id = f"bash_{bash_calls}"
        res = run_sandboxed_bash(
            cmd, data_dir=data_dir, repo_root=repo_root, session_dir=session_dir
        )
        step = {
            "id": call_id,
            "tool": "bash",
            "command": cmd,
            "status": "done",
            "exit_code": res.exit_code,
            "output": res.output,
            "truncated": res.truncated,
            "duration_ms": res.duration_ms,
        }
        tool_steps.append(step)
        trace_outputs.append(res.output)
        return step, res.output

    # Build deterministic bundle lookup to pick clean CLI queries
    bpath = data_dir / "domains" / domain_id / "releases" / version / "bundle.json"
    bundle = OntologyBundle.model_validate_json(bpath.read_text(encoding="utf-8"))
    matched_codes: list[str] = []
    for _k, term in sorted(
        _iter_terms(bundle, include_deprecated=False),
        key=lambda x: len(x[1].name),
        reverse=True,
    ):
        if len(term.code) >= 3 and term.code.lower() in q_clean.lower():
            if term.code not in matched_codes:
                matched_codes.append(term.code)
        elif len(term.name) >= 2 and term.name.lower() in q_clean.lower():
            if term.code not in matched_codes:
                matched_codes.append(term.code)

    commands: list[str] = []
    if len(matched_codes) >= 2:
        commands.append(
            f"python -m workbench.cli query paths --domain {domain_id} --start {matched_codes[0]} --target {matched_codes[1]} --max-hops 6"
        )
    if matched_codes:
        commands.append(
            f"python -m workbench.cli query detail --domain {domain_id} --term {matched_codes[0]}"
        )
    else:
        search_arg = json.dumps(q_clean[:32], ensure_ascii=False)
        commands.append(
            f"python -m workbench.cli query search --domain {domain_id} --q {search_arg}"
        )

    sections: list[str] = []
    for cmd in commands:
        call_id = f"bash_{bash_calls + 1}"
        yield _sse("tool_start", {"id": call_id, "tool": "bash", "command": cmd})
        step, out = exec_bash(cmd)
        yield _sse(
            "tool_end",
            {
                "id": step["id"],
                "tool": "bash",
                "command": cmd,
                "exit_code": step["exit_code"],
                "output": out,
                "truncated": step["truncated"],
                "duration_ms": step["duration_ms"],
            },
        )
        try:
            parsed = json.loads(out) if out.strip().startswith("{") else {}
        except json.JSONDecodeError:
            parsed = {}
        if "paths" in parsed and parsed["paths"]:
            p0 = parsed["paths"][0]
            chain = " → ".join(f"[{n['name']} · {n['code']}]" for n in p0.get("nodes", []))
            sections.append(f"**允许关系多跳路径（{p0['hops']} 跳）：**\n{chain}")
        elif parsed.get("found"):
            ev = (parsed.get("evidence") or [{}])[0]
            ref = f"{ev.get('source_id')}/{ev['doi']}" if ev.get("doi") else (ev.get("source_id") or parsed.get("source_note") or "")
            tag = f"[{parsed['code']} @ {bundle.version} | {ref}]" if ref else ""
            if tag:
                sections.append(
                    f"- **[{parsed['name']} · {parsed['code']}]**：{parsed.get('definition') or '已受控词项'} {tag}"
                )
        elif parsed.get("hits"):
            for h in parsed["hits"][:3]:
                ev_l = h.get("evidence") or []
                if not ev_l and not (h.get("source_note") or "").strip():
                    continue
                ev0 = ev_l[0] if ev_l else {}
                ref = f"{ev0.get('source_id')}/{ev0['doi']}" if ev0.get("doi") else (ev0.get("source_id") or h.get("source_note") or "")
                sections.append(
                    f"- **[{h['name']} · {h['code']}]**：{h.get('definition') or '已受控词项'} [{h['code']} @ {bundle.version} | {ref}]"
                )

    if not sections:
        answer_text = (
            f"拒答：在 `{domain_name} ({domain_id} @ {version})` 中未检索到与「{q_clean}」匹配且带有效文献/来源依据的受控词项。"
        )
        refused = True
        citations: list[dict[str, Any]] = []
    else:
        prefix = f"{reason_prefix}\n\n" if reason_prefix else ""
        answer_text = prefix + "\n\n".join(sections)
        refused = False
        cited_codes = _extract_codes_from_answer_and_traces(answer_text, trace_outputs)
        citations = _load_bundle_citations(data_dir, cited_codes, domain_id)

    for i in range(0, len(answer_text), 24):
        yield _sse("delta", {"text": answer_text[i : i + 24]})

    draft_files = list_session_draft_files(session_dir)
    elapsed_sec = time.monotonic() - started
    metrics = _compute_metrics(
        tokens_in=_approx_tokens(q_clean),
        tokens_out=_approx_tokens(answer_text),
        runtime_llm=runtime_llm,
        elapsed_sec=elapsed_sec,
        bash_calls=bash_calls,
    )
    save_session_turn(
        data_dir,
        session_id,
        domain_id=domain_id,
        version=version,
        user_text=q_clean,
        assistant_record={
            "id": f"a_{int(time.time() * 1000)}",
            "content": answer_text,
            "tools": tool_steps,
            "citations": citations,
            "metrics": metrics,
            "refused": refused,
            "mode": "offline_bash_sandbox",
            "model": runtime_llm.model,
            "draft_files": draft_files,
        },
        context_used_pct=metrics["context_used_pct"],
    )
    yield _sse("citations", {"citations": citations, "draft_files": draft_files})
    yield _sse("metrics", metrics)
    yield _sse(
        "done",
        {
            "session_id": session_id,
            "mode": "offline_bash_sandbox",
            "refused": refused,
            "model": runtime_llm.model,
        },
    )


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
) -> Iterator[str]:
    """Run FreeHand single-bash tool-calling loop with Seatbelt/Docker sandbox and session persistence."""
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

    yield _sse(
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
        yield _sse("delta", {"text": err_msg})
        metrics = _compute_metrics(
            tokens_in=0, tokens_out=_approx_tokens(err_msg), runtime_llm=runtime_llm,
            elapsed_sec=time.monotonic() - started, bash_calls=0,
        )
        yield _sse("citations", {"citations": [], "draft_files": []})
        yield _sse("metrics", metrics)
        yield _sse("done", {"session_id": sid, "mode": "sandbox_unavailable", "refused": True, "model": runtime_llm.model})
        return

    if not runtime_llm.online or not runtime_llm.base_url or not runtime_llm.api_key:
        yield from _offline_bash_agent(
            data_dir=data_dir, repo_root=repo_root, session_dir=sdir, session_id=sid,
            domain_id=domain_id, domain_name=domain_name, version=version,
            question=user_text, runtime_llm=runtime_llm,
        )
        return

    prior_meta = read_session_meta(sdir)
    last_pct = float(prior_meta.get("last_context_pct") or 0.0)
    sys_prompt = _build_system_prompt(domain_id, domain_name, version, last_pct)

    # Respect model-managed transcript.json if present; append new user prompt
    disk_history = read_transcript(sdir)
    chat_messages: list[dict[str, Any]] = [{"role": "system", "content": sys_prompt}]
    source_turns = disk_history if disk_history else messages[:-1]
    for turn in source_turns[-16:]:
        role = str(turn.get("role") or "").strip()
        content = str(turn.get("content") or "").strip()
        if role in {"user", "assistant"} and content:
            chat_messages.append({"role": role, "content": content})
    chat_messages.append({"role": "user", "content": user_text})

    endpoint = f"{runtime_llm.base_url.rstrip('/')}/chat/completions"
    headers = {"Authorization": f"Bearer {runtime_llm.api_key}", "Content-Type": "application/json"}

    tool_steps: list[dict[str, Any]] = []
    trace_outputs: list[str] = []
    final_chunks: list[str] = []
    emitted_delta = False
    tokens_in = 0
    tokens_out = 0
    bash_calls = 0

    try:
        for step_idx in range(MAX_REACT_STEPS):
            tc_acc: dict[int, dict[str, Any]] = {}
            round_text: list[str] = []
            round_reasoning: list[str] = []

            req_body = {
                "model": runtime_llm.model,
                "messages": chat_messages,
                "tools": _BASH_TOOL,
                "temperature": 0.1,
                "stream": True,
                "stream_options": {"include_usage": True},
            }
            with httpx.stream("POST", endpoint, headers=headers, json=req_body, timeout=45.0) as resp:
                resp.raise_for_status()
                for line in resp.iter_lines():
                    if not line or not line.startswith("data: "):
                        continue
                    raw = line[6:].strip()
                    if raw == "[DONE]":
                        break
                    try:
                        chunk = json.loads(raw)
                    except json.JSONDecodeError:
                        continue
                    usage = chunk.get("usage")
                    if isinstance(usage, dict):
                        tokens_in += int(usage.get("prompt_tokens") or 0)
                        tokens_out += int(usage.get("completion_tokens") or 0)
                    choices = chunk.get("choices") or []
                    if not choices:
                        continue
                    delta = choices[0].get("delta") or {}
                    if isinstance(delta.get("reasoning_content"), str):
                        round_reasoning.append(delta["reasoning_content"])
                    for tc in delta.get("tool_calls") or []:
                        idx = int(tc.get("index", 0))
                        entry = tc_acc.setdefault(
                            idx,
                            {"id": tc.get("id") or f"bash_{step_idx}_{idx}", "type": "function", "function": {"name": "", "arguments": ""}},
                        )
                        if tc.get("id"):
                            entry["id"] = tc["id"]
                        fn = tc.get("function") or {}
                        if fn.get("name"):
                            entry["function"]["name"] += str(fn["name"])
                        if fn.get("arguments"):
                            entry["function"]["arguments"] += str(fn["arguments"])
                    piece = delta.get("content")
                    if isinstance(piece, str) and piece:
                        round_text.append(piece)
                        final_chunks.append(piece)
                        emitted_delta = True
                        yield _sse("delta", {"text": piece})

            if tc_acc:
                ordered = [tc_acc[k] for k in sorted(tc_acc.keys())]
                asst_msg: dict[str, Any] = {"role": "assistant", "content": "".join(round_text) or "", "tool_calls": ordered}
                if round_reasoning:
                    asst_msg["reasoning_content"] = "".join(round_reasoning)
                chat_messages.append(asst_msg)

                for tc in ordered:
                    try:
                        args_obj = json.loads(tc["function"]["arguments"] or "{}")
                    except json.JSONDecodeError:
                        args_obj = {}
                    cmd = str((args_obj if isinstance(args_obj, dict) else {}).get("command") or "").strip()
                    bash_calls += 1
                    yield _sse("tool_start", {"id": tc["id"], "tool": "bash", "command": cmd})
                    res = run_sandboxed_bash(cmd, data_dir=data_dir, repo_root=repo_root, session_dir=sdir)
                    step_rec = {
                        "id": tc["id"],
                        "tool": "bash",
                        "command": cmd,
                        "status": "done",
                        "exit_code": res.exit_code,
                        "output": res.output,
                        "truncated": res.truncated,
                        "duration_ms": res.duration_ms,
                    }
                    tool_steps.append(step_rec)
                    trace_outputs.append(res.output)
                    yield _sse("tool_end", {k: v for k, v in step_rec.items() if k != "status"})
                    chat_messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": tc["id"],
                            "content": json.dumps({"exit_code": res.exit_code, "output": res.output, "truncated": res.truncated}, ensure_ascii=False),
                        }
                    )
                continue
            break
    except Exception:
        if not emitted_delta:
            yield from _offline_bash_agent(
                data_dir=data_dir, repo_root=repo_root, session_dir=sdir, session_id=sid,
                domain_id=domain_id, domain_name=domain_name, version=version,
                question=user_text, runtime_llm=runtime_llm,
                reason_prefix="（在线模型暂不可用，已切换至沙箱离线工具回退完成查证）",
            )
            return

    answer_text = "".join(final_chunks).strip()
    if not answer_text:
        yield from _offline_bash_agent(
            data_dir=data_dir, repo_root=repo_root, session_dir=sdir, session_id=sid,
            domain_id=domain_id, domain_name=domain_name, version=version,
            question=user_text, runtime_llm=runtime_llm,
        )
        return

    if tokens_in == 0:
        tokens_in = sum(_approx_tokens(str(m.get("content") or "")) for m in chat_messages)
    if tokens_out == 0:
        tokens_out = _approx_tokens(answer_text)

    cited_codes = _extract_codes_from_answer_and_traces(answer_text, trace_outputs)
    citations = _load_bundle_citations(data_dir, cited_codes, domain_id)
    refused = any(answer_text.startswith(m) for m in ("拒答", "当前本体版本未收录")) or (
        any(m in answer_text for m in _REFUSAL_WORDS) and not citations
    )
    if refused and not citations:
        citations = []

    draft_files = list_session_draft_files(sdir)
    metrics = _compute_metrics(
        tokens_in=tokens_in,
        tokens_out=tokens_out,
        runtime_llm=runtime_llm,
        elapsed_sec=time.monotonic() - started,
        bash_calls=bash_calls,
    )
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
            "mode": "online_freehand_bash",
            "model": runtime_llm.model,
            "draft_files": draft_files,
        },
        context_used_pct=metrics["context_used_pct"],
    )
    yield _sse("citations", {"citations": citations, "draft_files": draft_files})
    yield _sse("metrics", metrics)
    yield _sse("done", {"session_id": sid, "mode": "online_freehand_bash", "refused": refused, "model": runtime_llm.model})
