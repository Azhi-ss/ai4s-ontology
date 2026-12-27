"""Thin adapter bridging vendored microsoft/FreeHand runtime to AI4S Ontology SSE API."""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
import queue
import shutil
import threading
import time
from typing import Any, Callable, Iterator
import uuid

from workbench.meta_schema.atlas_v1 import module_label
from workbench.qa_engine.catalog_builder import write_session_catalog
from workbench.qa_engine.citation_verifier import (
    prewarm_citation_docs_async,
    reset_session_citations_file,
    verify_turn_citations_json,
)
from workbench.qa_engine.eval_telemetry import (
    build_done_sse_payload,
    build_turn_metrics_and_telemetry,
    extract_turn_journal_telemetry,
    resolve_pricing_per_token as _resolve_pricing_per_token,
    snapshot_journal_line_count,
)
from workbench.qa_engine.freehand_runtime import agent as fh_agent
from workbench.qa_engine.freehand_runtime import providers as fh_providers
from workbench.qa_engine.llm_config import RuntimeLlmConfig
from workbench.qa_engine.offline_bash import (
    approx_tokens,
    compute_turn_metrics,
    infer_refusal,
    sse_frame,
)
from workbench.qa_engine.offline_provider import ScriptedOfflineChatProvider, _parse_tool_meta
from workbench.qa_engine.qa_attachments import (
    format_qa_uploaded_files_context,
    sync_qa_attachments_to_session_dir,
)
from workbench.qa_engine.qa_cancel_registry import (
    attach_active_qa_agent,
    finalize_aborted_qa_turn,
    is_qa_session_deleted,
    preregister_active_qa_turn,
    unregister_active_qa_turn,
)
from workbench.qa_engine.qa_cite_cli import write_qa_cite_cli
from workbench.qa_engine.qa_contract_guard import (
    compose_initial_submit_text,
    normalize_effective_scopes,
    resolve_qa_harness_variant,
    run_agent_with_contract_heal,
    wrap_provider_with_retry,
)
from workbench.qa_engine.qa_native_tools import build_v2_native_tools
from workbench.qa_engine.qa_turn_controller import (
    resolve_qa_reasoning_effort,
    wrap_tool_handlers_with_stall_breaker,
)
from workbench.qa_engine.sandbox import (
    build_strict_env,
    detect_sandbox_status,
    make_freehand_bash_wrapper,
)
from workbench.qa_engine.sessions import (
    QaSessionDeletedError,
    create_session,
    get_session_dir,
    lock_session_scope,
    save_session_turn,
    validate_session_id,
)
from workbench.qa_engine.trace_extractor import (
    build_scopes_context_block,
    extract_trace_step,
)
from workbench.qa_engine.web_search_bridge import (
    QaSearchLoopbackBridge,
    write_qa_search_cli,
)

VENDORED_PROMPT_PATH = Path(__file__).resolve().parent / "freehand_runtime" / "prompt.md"
DEFAULT_QA_MAX_TURNS = 12
_SENTINEL = object()
logger = logging.getLogger(__name__)


def build_domain_context_block(
    domain_id: str,
    domain_name: str,
    version: str,
    *,
    web_search_enabled: bool = True,
) -> str:
    """Single-domain wrapper around `build_scopes_context_block`."""
    return build_scopes_context_block(
        [{"domain_id": domain_id, "display_name": domain_name, "version": version}],
        web_search_enabled=web_search_enabled,
    )


def build_freehand_config(
    *,
    data_dir: Path,
    repo_root: Path,
    session_dir: Path,
    runtime_llm: RuntimeLlmConfig,
    allowed_scopes: list[dict[str, str]] | None = None,
    bridge_port: int | None = None,
    bridge_token: str | None = None,
    bridge_socket_path: Path | None = None,
    max_turns: int = DEFAULT_QA_MAX_TURNS,
    max_cost_usd: float | None = None,
    harness_variant: str | None = None,
) -> dict[str, Any]:
    """Build FreeHand config.json payload (NEVER contains any API key or secret)."""
    variant = resolve_qa_harness_variant(harness_variant)
    strict_env = build_strict_env(
        data_dir,
        repo_root,
        session_dir,
        allowed_scopes=allowed_scopes,
        bridge_port=bridge_port,
        bridge_token=bridge_token,
        bridge_socket_path=bridge_socket_path,
    )
    effort_env = (os.environ.get("ONTOLOGY_LLM_REASONING_EFFORT") or "").strip()
    reasoning_effort = resolve_qa_reasoning_effort(runtime_llm.model, effort_env)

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
        "compaction": {"enabled": True, "threshold_tokens": None, "reserve_tokens": 0, "keep_recent_tokens": 20000},
        "workdir": str(session_dir.resolve()),
        "bash_timeout_s": 30,
        "tool_output_max_chars": 40000,
        "status_line": True,
        "max_turns": max_turns,
        "max_cost_usd": max_cost_usd,
        "pricing_per_token": _resolve_pricing_per_token(runtime_llm),
        "context_window": runtime_llm.context_window,
        "shell_environment_policy": {"inherit": "none", "ignore_default_excludes": False, "set": strict_env},
        "send_reasoning": "auto",
        "retry_budget_s": 45.0 if variant in ("v1", "v2") else 15.0,
        "request_max_retries": 4 if variant in ("v1", "v2") else 2,
        "stream_max_retries": 4 if variant in ("v1", "v2") else 2,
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
    bridge_port: int | None = None,
    bridge_token: str | None = None,
    bridge_socket_path: Path | None = None,
    max_turns: int = DEFAULT_QA_MAX_TURNS,
    max_cost_usd: float | None = None,
    harness_variant: str | None = None,
    deadline_monotonic: float | None = None,
    web_search_enabled: bool = False,
    bridge: Any | None = None,
    is_offline: bool = False,
) -> fh_agent.Agent:
    """Initialize vendored FreeHand Agent with read-only `CATALOG.md`, `qa_search.py`, and variant hooks."""
    del on_graph_complete
    # Direct low-level factory calls default to pure single-bash unless variant is specified
    # (production `stream_freehand_agent_chat` explicitly passes `resolve_qa_harness_variant(...)` -> v2).
    variant = resolve_qa_harness_variant(
        harness_variant if harness_variant is not None else (os.environ.get("QA_HARNESS_VARIANT") or "baseline")
    )
    session_dir.mkdir(parents=True, exist_ok=True)
    (session_dir / ".tmp").mkdir(parents=True, exist_ok=True)
    shutil.copyfile(VENDORED_PROMPT_PATH, session_dir / "prompt.md")
    if allowed_scopes:
        write_session_catalog(data_dir, session_dir, allowed_scopes)
    write_qa_search_cli(session_dir)
    if variant in ("v1", "v2"):
        write_qa_cite_cli(session_dir)

    cfg = build_freehand_config(
        data_dir=data_dir, repo_root=repo_root, session_dir=session_dir, runtime_llm=runtime_llm,
        allowed_scopes=allowed_scopes, bridge_port=bridge_port, bridge_token=bridge_token,
        bridge_socket_path=bridge_socket_path, max_turns=max_turns, max_cost_usd=max_cost_usd,
        harness_variant=variant,
    )
    (session_dir / "config.json").write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    agent = fh_agent.Agent(root=session_dir)
    agent.log_to_stderr = False
    agent.start()
    if variant == "v2" and allowed_scopes:
        extra_specs, extra_handlers = build_v2_native_tools(
            data_dir=data_dir, session_dir=session_dir, allowed_scopes=allowed_scopes,
            corpus_dir=corpus_dir, web_search_enabled=web_search_enabled,
            bridge=bridge, is_offline=is_offline,
        )
        agent.extra_tools = extra_specs
        agent.tool_handlers.update(wrap_tool_handlers_with_stall_breaker(extra_handlers))
    else:
        agent.extra_tools = []
    agent.bash_argv_wrapper = make_freehand_bash_wrapper(
        data_dir=data_dir,
        repo_root=repo_root,
        session_dir=session_dir,
        trace_dir=agent.trace.dir,
        allowed_scopes=allowed_scopes,
        corpus_dir=corpus_dir,
        bridge_port=bridge_port,
        bridge_token=bridge_token,
        bridge_socket_path=bridge_socket_path,
    )

    # Keep API key strictly in backend process memory — never write it to files or child env.
    if runtime_llm.online and runtime_llm.api_key:
        secret_key = runtime_llm.api_key
        agent.credentials = lambda force_refresh=False: (secret_key, "api_key")  # type: ignore[method-assign]
    else:
        agent.credentials = lambda force_refresh=False: (None, "none")  # type: ignore[method-assign]

    if provider_override is not None:
        agent.provider = provider_override
    elif variant in ("v1", "v2") and runtime_llm.online:
        agent.provider = wrap_provider_with_retry(
            agent.provider,
            max_retries=4,
            deadline_monotonic=deadline_monotonic,
        )
    return agent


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
    web_search_enabled: bool = True,
    provider_override: Any | None = None,
    harness_variant: str | None = None,
    deadline_monotonic: float | None = None,
    owner_key: str = "local",
    cancel_event: threading.Event | None = None,
) -> Iterator[str]:
    """Stream a user turn through vendored FreeHand Agent inside mandatory OS sandbox."""
    started = time.monotonic()
    variant = resolve_qa_harness_variant(harness_variant)
    effective_scopes = normalize_effective_scopes(
        scopes=scopes, domain_id=domain_id, domain_name=domain_name, version=version
    )
    if not effective_scopes:
        yield sse_frame("delta", {"text": "请至少锁定一个领域知识库范围后再发起问答（fail-closed）。"})
        yield sse_frame("citations", {"citations": [], "draft_files": []})
        yield sse_frame("done", {"session_id": session_id or "", "scopes": [], "scope_locked": True, "web_search_enabled": bool(web_search_enabled), "mode": "scope_empty_refused", "refused": True, "model": runtime_llm.model})
        return

    persisted_scopes = [
        {"domain_id": s["domain_id"], "version": s["version"], **({"module_id": s["module_id"]} if s.get("module_id") else {})}
        for s in effective_scopes
    ]
    primary_mod = persisted_scopes[0].get("module_id") or ""
    primary = effective_scopes[0]
    primary_domain_id, primary_domain_name, primary_version = primary["domain_id"], primary["display_name"], primary["version"]

    sid = validate_session_id(session_id) if session_id else f"chat_{uuid.uuid4().hex[:12]}"
    try:
        cancel_ev = preregister_active_qa_turn(data_dir, sid, cancel_event)
    except QaSessionDeletedError:
        yield sse_frame("done", {"session_id": sid, "scopes": persisted_scopes, "scope_locked": True, "web_search_enabled": bool(web_search_enabled), "mode": "deleted", "refused": True, "model": runtime_llm.model})
        return

    bridge: QaSearchLoopbackBridge | None = None
    turn_persisted = False
    try:
        if cancel_ev.is_set() or is_qa_session_deleted(data_dir, sid):
            yield sse_frame("done", {"session_id": sid, "scopes": persisted_scopes, "scope_locked": True, "web_search_enabled": bool(web_search_enabled), "mode": "deleted", "refused": True, "model": runtime_llm.model})
            return
        session_info = create_session(
            data_dir, scopes=persisted_scopes, session_id=sid, web_search_enabled=web_search_enabled,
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
                "module_id": primary_mod,
                "scopes": persisted_scopes,
                "scope_locked": bool(sandbox_status.available or session_info.get("scope_locked")),
                "web_search_enabled": bool(web_search_enabled),
                "online": runtime_llm.online,
                "model": runtime_llm.model,
                "sandbox": sandbox_status.to_dict(),
            },
        )

        if not sandbox_status.available:
            err_msg = "当前运行环境无可用系统沙箱（Seatbelt/Docker），已拒绝执行不安全的宿主 shell。"
            yield sse_frame("delta", {"text": err_msg})
            metrics = compute_turn_metrics(tokens_in=0, tokens_out=approx_tokens(err_msg), context_tokens=approx_tokens(err_msg), runtime_llm=runtime_llm, elapsed_sec=time.monotonic() - started, bash_calls=0)
            yield sse_frame("citations", {"citations": [], "draft_files": []})
            yield sse_frame("metrics", metrics)
            yield sse_frame("done", {"session_id": sid, "scopes": persisted_scopes, "scope_locked": True, "web_search_enabled": bool(web_search_enabled), "mode": "sandbox_unavailable", "refused": True, "model": runtime_llm.model})
            return

        is_offline = (
            provider_override is None
            and (not runtime_llm.online or not runtime_llm.base_url or not runtime_llm.api_key)
        )
        effective_provider = provider_override
        if is_offline:
            effective_provider = ScriptedOfflineChatProvider(
                data_dir=data_dir, scopes=effective_scopes, question=user_text, web_search_enabled=web_search_enabled,
            )

        bridge_port: int | None = None
        bridge_token: str | None = None
        bridge_socket_path: Path | None = None
        if web_search_enabled:
            bridge = QaSearchLoopbackBridge(enabled=True, stub_mode=is_offline)
            bridge_port = bridge.start()
            bridge_token = bridge.token
            bridge_socket_path = bridge.socket_path

        synced_uploads = sync_qa_attachments_to_session_dir(
            data_dir=data_dir, owner_key=owner_key, qa_session_id=sid, session_dir=sdir
        )
        uploads_ctx = format_qa_uploaded_files_context(synced_uploads)
        last_tool_hook: dict[str, tuple[int, int] | None] = {"last": None}

        def _on_post_bash(cmd: str, rc: int, dur: float) -> None:
            last_tool_hook["last"] = (int(rc), int(round(dur * 1000)))

        agent = prepare_freehand_agent(
            data_dir=data_dir,
            repo_root=repo_root,
            session_dir=sdir,
            runtime_llm=runtime_llm,
            allowed_scopes=effective_scopes,
            corpus_dir=corpus_dir,
            provider_override=effective_provider,
            bridge_port=bridge_port,
            bridge_token=bridge_token,
            bridge_socket_path=bridge_socket_path,
            harness_variant=variant,
            deadline_monotonic=deadline_monotonic,
            web_search_enabled=web_search_enabled,
            bridge=bridge,
            is_offline=is_offline,
        )
        attach_active_qa_agent(data_dir, sid, cancel_ev, agent)
        reset_session_citations_file(sdir)
        prewarm_citation_docs_async(data_dir, persisted_scopes, [])

        if not agent.items:
            submit_text = compose_initial_submit_text(
                variant=variant,
                effective_scopes=effective_scopes,
                web_search_enabled=web_search_enabled,
                user_text=(uploads_ctx + user_text) if uploads_ctx else user_text,
            )
        else:
            toggle_note = (
                "[本轮联网补充开关：已开启 — 馆藏优先；仅限当前锁定模块范围内馆藏未覆盖时可运行 `python3 qa_search.py search \"<关键词>\"` 或 `python3 qa_search.py fetch \"<url>\"`，并将外部引用写入 `./citations.json`；若问题跨模块，严禁调用 `qa_search.py` 并直接输出 `qa-module-redirect` 分流块]\n"
                if web_search_enabled
                else "[本轮联网补充开关：已关闭 — 100% 离线严守馆藏，禁止运行 `qa_search.py`；馆藏未涉及处请如实说明「当前所选领域的入库文献未涉及该内容」]\n"
            )
            if primary_mod:
                toggle_note = f"[单模块锁定：{primary_domain_name} · {primary_mod} {module_label(primary_mod)}]\n" + toggle_note
            submit_text = toggle_note + uploads_ctx + user_text

        before_meta = dict(agent.meta)
        journal_start_line = snapshot_journal_line_count(sdir)
        start_turn_num = int(before_meta.get("turn") or 0)
        reminded_turns: set[int] = set()
        ev_queue: queue.Queue[str | object] = queue.Queue()
        tool_steps: list[dict[str, Any]] = []
        trace_steps: list[dict[str, Any]] = []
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
                cmd = str(args.get("command") or "")
                desc = str(args.get("description") or "")
                last_tool_hook["last"] = None
                active_tool["id"] = call_id
                active_tool["step_no"] = tool_counter
                active_tool["t0"] = time.monotonic()
                active_tool["tool"] = tool_name
                active_tool["command"] = cmd
                active_tool["description"] = desc
                active_tool["completed"] = False
                active_tool["trace_step"] = None
                preview_trace = extract_trace_step(
                    step=tool_counter, command=cmd, description=desc, duration_ms=0,
                    data_dir=data_dir, repo_root=repo_root, session_dir=sdir,
                    tool_name=tool_name, tool_args=args, scopes=persisted_scopes,
                )
                active_tool["trace_step"] = preview_trace
                ev_queue.put(
                    sse_frame(
                        "tool_start",
                        {
                            "id": call_id,
                            "tool": tool_name,
                            "command": cmd,
                            "description": desc,
                            "trace_step": preview_trace,
                        },
                    )
                )
            elif kind == "tool_end":
                args = data.get("args") if isinstance(data.get("args"), dict) else {}
                result_text = str(data.get("result") or "")
                tool_name = str(data.get("name") or active_tool.get("tool") or "bash")
                call_id = str(
                    active_tool.get("id")
                    or f"{tool_name}_{agent.meta.get('turn', 0)}_{tool_counter}"
                )
                step_no = int(active_tool.get("step_no") or max(1, tool_counter))
                fallback_ms = int(
                    round(
                        (time.monotonic() - float(active_tool.get("t0") or time.monotonic()))
                        * 1000
                    )
                )
                rc, dur_ms, truncated = _parse_tool_meta(
                    result_text, last_tool_hook["last"], fallback_ms
                )
                last_tool_hook["last"] = None
                cmd_summary = str(args.get("command") or active_tool.get("command") or "")
                desc_text = str(
                    args.get("description") or active_tool.get("description") or ""
                )
                final_trace = extract_trace_step(
                    step=step_no, command=cmd_summary, description=desc_text,
                    output=result_text, duration_ms=dur_ms,
                    data_dir=data_dir, repo_root=repo_root, session_dir=sdir,
                    tool_name=tool_name, tool_args=args, scopes=persisted_scopes,
                )
                trace_steps.append(final_trace)
                active_tool["completed"] = True
                if final_trace.get("library_hits") or (sdir / "citations.json").is_file():
                    prewarm_citation_docs_async(
                        data_dir,
                        persisted_scopes,
                        list(final_trace.get("library_hits") or []),
                        session_dir=sdir,
                    )
                step_rec = {
                    "id": call_id,
                    "tool": tool_name,
                    "command": cmd_summary,
                    "description": desc_text,
                    "status": "done",
                    "exit_code": rc,
                    "output": result_text,
                    "truncated": truncated,
                    "duration_ms": dur_ms,
                    "duration": round(dur_ms / 1000.0, 3),
                }
                tool_steps.append(step_rec)
                ev_queue.put(
                    sse_frame(
                        "tool_end",
                        {
                            **{k: v for k, v in step_rec.items() if k != "status"},
                            "trace_step": final_trace,
                        },
                    )
                )
                used_turns = int(agent.meta.get("turn") or 0) - start_turn_num
                if used_turns >= 7 and used_turns not in reminded_turns:
                    reminded_turns.add(used_turns)
                    if used_turns >= 11:
                        agent.append_note(
                            "[harness] 已达第 11/12 轮（最后 1 轮）：严禁再调用 bash 工具！请立即基于已获取证据直接输出完整专业回答！"
                        )
                    elif used_turns >= 9:
                        agent.append_note(
                            f"[harness] 已用 {used_turns}/12 轮（仅剩 {12 - used_turns} 轮）：严禁再做任何检索！请在本步立即写好 ./citations.json 并在下一步直接输出完整回答！"
                        )
                    else:
                        agent.append_note(
                            f"[harness] 已用 {used_turns}/12 轮：请停止扩展检索，下一轮将已核实的引用写入 ./citations.json 并尽快输出回答。"
                        )

        agent.post_bash_hook = _on_post_bash
        agent.observer = _on_observe

        result_box: dict[str, Any] = {
            "status": "error",
            "summary": "",
            "error": None,
            "self_heal_triggered": False,
            "self_heal_issues": [],
        }

        def _run_agent() -> None:
            try:
                st, summary, healed, heal_issues = run_agent_with_contract_heal(
                    agent=agent,
                    submit_text=submit_text,
                    variant=variant,
                    is_offline=is_offline,
                    cancel_ev=cancel_ev,
                    emitted_chunks=emitted_chunks,
                    ev_queue=ev_queue,
                    data_dir=data_dir,
                    session_dir=sdir,
                    persisted_scopes=persisted_scopes,
                    corpus_dir=corpus_dir,
                    web_search_enabled=web_search_enabled,
                    bridge=bridge,
                    primary_mod=primary_mod,
                    default_max_turns=DEFAULT_QA_MAX_TURNS,
                    deadline_monotonic=deadline_monotonic,
                )
                result_box["status"] = st
                result_box["summary"] = summary
                result_box["self_heal_triggered"] = healed
                result_box["self_heal_issues"] = heal_issues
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

        stream_aborted = False
        saw_sentinel = False
        aborted_turn: tuple[str, dict[str, Any]] | None = None

        try:
            while True:
                if cancel_ev.is_set():
                    stream_aborted = True
                    break
                if deadline_monotonic is not None and time.monotonic() >= deadline_monotonic:
                    cancel_ev.set()
                    agent.cancel()
                    stream_aborted = True
                    break
                try:
                    item = ev_queue.get(timeout=0.2)
                except queue.Empty:
                    if cancel_ev.is_set():
                        stream_aborted = True
                        break
                    yield ": ping\n\n"
                    continue
                if item is _SENTINEL:
                    saw_sentinel = True
                    break
                yield str(item)
        except GeneratorExit:
            stream_aborted = True
            cancel_ev.set()
            raise
        finally:
            is_aborted = stream_aborted or (not saw_sentinel)
            if is_aborted:
                cancel_ev.set()
            if worker.is_alive():
                agent.cancel()
                worker.join(timeout=3.0)
            if (is_aborted or str(result_box.get("status") or "") == "cancelled") and not turn_persisted:
                try:
                    aborted_turn = finalize_aborted_qa_turn(
                        data_dir=data_dir, session_id=sid, persisted_scopes=persisted_scopes,
                        user_text=user_text, submit_text=submit_text, emitted_chunks=emitted_chunks,
                        tool_steps=tool_steps, trace_steps=trace_steps, active_tool=active_tool,
                        runtime_llm=runtime_llm, started=started, turn_num=int(agent.meta.get("turn") or 0),
                        web_search_enabled=web_search_enabled, persist=True,
                    )
                    turn_persisted = True
                except Exception:  # noqa: BLE001
                    logger.warning("Failed to persist aborted QA turn for %s", sid, exc_info=True)

        if aborted_turn is not None or stream_aborted or str(result_box.get("status") or "") == "cancelled":
            if aborted_turn is not None:
                ab_answer, ab_metrics = aborted_turn
            else:
                ab_answer = "本轮知识问答已停止生成。"
                ab_metrics = compute_turn_metrics(
                    tokens_in=max(approx_tokens(submit_text), 1), tokens_out=approx_tokens(ab_answer),
                    context_tokens=approx_tokens(submit_text) + approx_tokens(ab_answer),
                    runtime_llm=runtime_llm, elapsed_sec=time.monotonic() - started,
                    bash_calls=sum(1 for s in tool_steps if s.get("tool") == "bash"),
                )
            ab_jinfo = extract_turn_journal_telemetry(sdir, start_line=journal_start_line)
            yield sse_frame("citations", {"citations": [], "draft_files": []})
            yield sse_frame("metrics", ab_metrics)
            yield sse_frame("done", {
                "session_id": sid, "scopes": persisted_scopes, "scope_locked": True,
                "web_search_enabled": bool(web_search_enabled), "mode": "aborted",
                "refused": False, "model": runtime_llm.model,
                "served_model": ab_jinfo["served_model"],
                "served_models": ab_jinfo["served_models"],
                "stop_reason": "cancelled",
                "had_incomplete": bool(ab_jinfo["had_incomplete"]),
                "trace_steps": trace_steps, "aborted_message": ab_answer,
            })
            return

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

        answer_text = (
            summary.strip()
            if (status in ("replied", "done") and summary.strip())
            else ("".join(emitted_chunks).strip() or summary.strip())
        )

        verify_t0 = time.monotonic()
        recorded_urls = dict(bridge.recorded_urls) if bridge is not None else {}
        citations = verify_turn_citations_json(
            data_dir=data_dir,
            session_dir=sdir,
            answer_text=answer_text,
            scopes=persisted_scopes,
            corpus_dir=corpus_dir,
            web_search_enabled=web_search_enabled,
            recorded_web_urls=recorded_urls,
            offline_stub=is_offline,
        )
        citation_verify_ms = round((time.monotonic() - verify_t0) * 1000.0, 2)

        refused = infer_refusal(answer_text, citations) or (
            status == "error" and not interrupted_midstream
        )
        if refused and not citations:
            citations = []

        metrics, eval_telemetry = build_turn_metrics_and_telemetry(
            session_dir=sdir,
            before_meta=before_meta,
            after_meta=dict(agent.meta),
            journal_start_line=journal_start_line,
            fh_status=status,
            wall_clock_s=time.monotonic() - started,
            runtime_llm=runtime_llm,
            submit_text=submit_text,
            answer_text=answer_text,
            tool_steps=tool_steps,
            is_offline=is_offline,
            citation_verify_ms=citation_verify_ms,
        )

        eval_telemetry["harness_variant"] = variant
        eval_telemetry["self_heal_triggered"] = bool(result_box.get("self_heal_triggered"))
        eval_telemetry["self_heal_issues"] = list(result_box.get("self_heal_issues") or [])

        if is_offline:
            mode_name = "offline_bash_sandbox"
        elif interrupted_midstream:
            mode_name = "online_freehand_bash_interrupted"
        elif status == "error":
            mode_name = "online_freehand_bash_error"
        else:
            mode_name = "online_freehand_bash"

        if not is_qa_session_deleted(data_dir, sid):
            save_session_turn(
                data_dir,
                sid,
                scopes=persisted_scopes,
                user_text=user_text,
                assistant_record={
                    "id": f"a_{int(time.time() * 1000)}",
                    "content": answer_text,
                    "tools": tool_steps,
                    "trace_steps": trace_steps,
                    "citations": citations,
                    "metrics": metrics,
                    "eval_telemetry": eval_telemetry,
                    "refused": refused,
                    "mode": mode_name,
                    "model": runtime_llm.model,
                    "served_model": eval_telemetry["served_model"],
                    "served_models": eval_telemetry["served_models"],
                    "stop_reason": eval_telemetry["stop_reason"],
                    "had_incomplete": eval_telemetry["had_incomplete"],
                    "web_search_enabled": bool(web_search_enabled),
                    "draft_files": [],
                },
                context_used_pct=metrics["context_used_pct"],
                web_search_enabled=web_search_enabled,
            )
        turn_persisted = True
        yield sse_frame("citations", {"citations": citations, "draft_files": []})
        yield sse_frame("metrics", metrics)
        yield sse_frame(
            "done",
            build_done_sse_payload(
                session_id=sid,
                scopes=persisted_scopes,
                web_search_enabled=web_search_enabled,
                mode_name=mode_name,
                refused=refused,
                model=runtime_llm.model,
                eval_telemetry=eval_telemetry,
                trace_steps=trace_steps,
            ),
        )
    finally:
        unregister_active_qa_turn(data_dir, sid, cancel_ev)
        if bridge is not None:
            bridge.stop()
