"""Minimal FreeHand single-bash tool harness running strictly inside OS sandbox."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Iterator

import httpx

from workbench.qa_engine.llm_config import RuntimeLlmConfig
from workbench.qa_engine.offline_bash import (
    approx_tokens,
    compute_turn_metrics,
    extract_cited_codes,
    infer_refusal,
    load_bundle_citations,
    run_offline_bash_fallback,
    sse_frame,
)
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
    """Run FreeHand single-bash ReAct loop inside Seatbelt/Docker with session persistence."""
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
            {"session_id": sid, "mode": "sandbox_unavailable", "refused": True, "model": runtime_llm.model},
        )
        return

    if not runtime_llm.online or not runtime_llm.base_url or not runtime_llm.api_key:
        yield from run_offline_bash_fallback(
            data_dir=data_dir,
            repo_root=repo_root,
            session_dir=sdir,
            session_id=sid,
            domain_id=domain_id,
            domain_name=domain_name,
            version=version,
            question=user_text,
            runtime_llm=runtime_llm,
        )
        return

    prior_meta = read_session_meta(sdir)
    last_pct = float(prior_meta.get("last_context_pct") or 0.0)
    sys_prompt = _build_system_prompt(domain_id, domain_name, version, last_pct)

    disk_history = read_transcript(sdir)
    chat_messages: list[dict[str, Any]] = [{"role": "system", "content": sys_prompt}]
    for turn in (disk_history if disk_history else messages[:-1])[-16:]:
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
    interrupted_midstream = False
    tokens_in = 0
    tokens_out = 0
    last_round_in = 0
    last_round_out = 0

    try:
        for step_idx in range(MAX_REACT_STEPS):
            tc_acc: dict[int, dict[str, Any]] = {}
            round_text: list[str] = []
            round_reasoning: list[str] = []
            round_in = 0
            round_out = 0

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
                        if usage.get("prompt_tokens") is not None:
                            round_in = int(usage.get("prompt_tokens") or 0)
                        if usage.get("completion_tokens") is not None:
                            round_out = int(usage.get("completion_tokens") or 0)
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
                            {
                                "id": tc.get("id") or f"bash_{step_idx}_{idx}",
                                "type": "function",
                                "function": {"name": "", "arguments": ""},
                            },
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
                        yield sse_frame("delta", {"text": piece})

            if round_in:
                tokens_in += round_in
                last_round_in = round_in
            if round_out:
                tokens_out += round_out
                last_round_out = round_out

            if tc_acc:
                ordered = [tc_acc[k] for k in sorted(tc_acc.keys())]
                asst_msg: dict[str, Any] = {
                    "role": "assistant",
                    "content": "".join(round_text) or "",
                    "tool_calls": ordered,
                }
                if round_reasoning:
                    asst_msg["reasoning_content"] = "".join(round_reasoning)
                chat_messages.append(asst_msg)

                for tc in ordered:
                    try:
                        args_obj = json.loads(tc["function"]["arguments"] or "{}")
                    except json.JSONDecodeError:
                        args_obj = {}
                    cmd = str((args_obj if isinstance(args_obj, dict) else {}).get("command") or "").strip()
                    yield sse_frame("tool_start", {"id": tc["id"], "tool": "bash", "command": cmd})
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
                    yield sse_frame("tool_end", {k: v for k, v in step_rec.items() if k != "status"})
                    chat_messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": tc["id"],
                            "content": json.dumps(
                                {"exit_code": res.exit_code, "output": res.output, "truncated": res.truncated},
                                ensure_ascii=False,
                            ),
                        }
                    )
                continue
            break
    except Exception:
        if not emitted_delta:
            yield from run_offline_bash_fallback(
                data_dir=data_dir,
                repo_root=repo_root,
                session_dir=sdir,
                session_id=sid,
                domain_id=domain_id,
                domain_name=domain_name,
                version=version,
                question=user_text,
                runtime_llm=runtime_llm,
                reason_prefix="（在线模型暂不可用，已切换至沙箱离线工具回退完成查证）",
            )
            return
        interrupted_midstream = True
        notice = "\n\n[流式连接中断，已保留已生成内容]"
        final_chunks.append(notice)
        yield sse_frame("delta", {"text": notice})

    answer_text = "".join(final_chunks).strip()
    if not answer_text:
        yield from run_offline_bash_fallback(
            data_dir=data_dir,
            repo_root=repo_root,
            session_dir=sdir,
            session_id=sid,
            domain_id=domain_id,
            domain_name=domain_name,
            version=version,
            question=user_text,
            runtime_llm=runtime_llm,
        )
        return

    approx_ctx = sum(approx_tokens(str(m.get("content") or "")) for m in chat_messages)
    if tokens_in == 0:
        tokens_in = approx_ctx
    if tokens_out == 0:
        tokens_out = approx_tokens(answer_text)
    ctx_tokens = (last_round_in + last_round_out) if last_round_in else (approx_ctx + approx_tokens(answer_text))

    citations = load_bundle_citations(
        data_dir, extract_cited_codes(answer_text, trace_outputs), domain_id
    )
    refused = infer_refusal(answer_text, citations)
    if refused and not citations:
        citations = []

    draft_files = list_session_draft_files(sdir)
    metrics = compute_turn_metrics(
        tokens_in=tokens_in,
        tokens_out=tokens_out,
        context_tokens=ctx_tokens,
        runtime_llm=runtime_llm,
        elapsed_sec=time.monotonic() - started,
        bash_calls=len(tool_steps),
    )
    mode_name = "online_freehand_bash_interrupted" if interrupted_midstream else "online_freehand_bash"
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
    yield sse_frame("done", {"session_id": sid, "mode": mode_name, "refused": refused, "model": runtime_llm.model})
