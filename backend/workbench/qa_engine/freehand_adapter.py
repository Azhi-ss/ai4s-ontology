"""Thin adapter bridging vendored microsoft/FreeHand runtime to Ontology Workbench SSE API."""

from __future__ import annotations

import json
import os
from pathlib import Path
import queue
import shutil
import threading
import time
from typing import Any, Callable, Iterator

from workbench.qa_engine.catalog_builder import write_session_catalog
from workbench.qa_engine.citation_verifier import (
    reset_session_citations_file,
    verify_turn_citations_json,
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
from workbench.qa_engine.sandbox import (
    build_strict_env,
    detect_sandbox_status,
    make_freehand_bash_wrapper,
)
from workbench.qa_engine.sessions import (
    create_session,
    get_session_dir,
    lock_session_scope,
    save_session_turn,
)
from workbench.qa_engine.web_search_bridge import (
    QaSearchLoopbackBridge,
    write_qa_search_cli,
)

VENDORED_PROMPT_PATH = Path(__file__).resolve().parent / "freehand_runtime" / "prompt.md"
DEFAULT_QA_MAX_TURNS = 12
_SENTINEL = object()


def build_scopes_context_block(
    scopes: list[dict[str, str]],
    *,
    web_search_enabled: bool = True,
) -> str:
    """First-message `<context>` block (~28 lines) for pure domain-knowledge FreeHand QA."""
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
    if web_search_enabled:
        web_rule = (
            "2. 联网补充（本轮已开启）：馆藏优先！仅当馆藏 `parsed/*.md` 未覆盖所问内容或缺少关键技术细节时，\n"
            "   调用 `python3 qa_search.py search \"<关键词>\"`（必要时 `python3 qa_search.py fetch \"<url>\"`）补充检索开放学术论文与专业技术网页。"
        )
    else:
        web_rule = (
            "2. 联网补充（本轮已关闭）：100% 离线严守馆藏！本轮禁止调用 `qa_search.py`；\n"
            "   馆藏文献未涉及的部分请如实说明「当前所选领域的入库文献未涉及该内容」，绝不凭记忆编造数值或出处。\n"
            "   （若后续轮次用户开启联网补充，届时可用 `python3 qa_search.py search \"<关键词>\"` 与 `python3 qa_search.py fetch \"<url>\"`。）"
        )

    return (
        "<context>\n"
        "<workspace_context>\n"
        "角色定位：\n"
        "- 你是面向行业工程师与科研人员的【纯领域知识问答助手】，用自然、严谨的专业中文直接解释工艺流程、材料机理、设备条件与技术指标本身。\n"
        "领域回答红线：\n"
        "- 严禁谈论“本体如何建模”，严禁提及 TBox/ABox、父类/子类/模块归属、建模规则编号或生成本体草稿文件。\n"
        "- 严禁输出任何英文驼峰类/关系编码或 `[名称 · Code]`、`[Code @ ver]` 节点标签。\n"
        "- 严禁凭模型记忆编造无出处的具体数值、标准号或假链接。\n"
        "已锁定领域知识库范围（未选领域已被系统沙箱隔离阻断）：\n"
        f"{scope_lines}\n"
        "工作区只读索引与私有目录（单一 bash 工具）：\n"
        "- `./CATALOG.md`（只读）：所选领域已入库馆藏文献表（含 `$ONTOLOGY_DATA_DIR/domains/<id>/parsed/*.md` 路径）与业务术语页码线索。\n"
        "- `./qa_search.py`（只读）：受控联网补充脚本（仅在当轮开启联网补充时可用：`search \"<关键词>\"` / `fetch \"<url>\"`）。\n"
        "- `$TMPDIR`（可写私有临时目录）：禁止写 `/tmp`；如需写临时脚本或中间文件，请写入 `$TMPDIR`。\n"
        "检索执行顺序（硬上限 12 轮，目标在 3～5 轮内完成检索、精选 3～6 条最核心出处，回答精炼在 800～1400 字）：\n"
        "1. 第 1 步先读 `./CATALOG.md` 选定 2～4 篇最核心馆藏文献，第 2～3 步用单条批量命令同时扫描多篇 `parsed/*.md` 并提取章节/物理页码（不要逐篇单步漫游，也不要翻查 `releases/` 下的元模型文件）。\n"
        f"{web_rule}\n"
        "引用角标与 `./citations.json` 核验契约（结束本轮回答前必须执行）：\n"
        "- 调用 bash 期间不要输出英文过渡语；最终回答正文中仅用连续数字角标 `[1]`、`[2]` 标明出处，不要在文末提及 `citations.json` 或内部文件名；仅来自 `parsed/*.md` 的连续逐字原话可加双引号引用。\n"
        "- 结束本轮前必须将实际引用的出处数组写入当前目录 `./citations.json`（无引用则写 `[]`）：\n"
        "  - 馆藏项字段：`ref` (int), `source_type` (\"library\"), `domain_id`, `source_id`, `location` (\"物理第N页 ¶n\" 或 \"章节 ¶n\"), `quote` (逐字原句，若仅概括该页内容则留空串 \"\"), `summary` (来源要点概括)。\n"
        "  - 外部项字段：`ref` (int), `source_type` (\"web\"), `title`, `url` (须为当轮 `qa_search.py` 返回的真实 http/https 链接), `snippet`, `source_label`。\n"
        "</workspace_context>\n"
        "</context>\n\n"
    )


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
    bridge_port: int | None = None,
    bridge_token: str | None = None,
    max_turns: int = DEFAULT_QA_MAX_TURNS,
    max_cost_usd: float = 1.0,
) -> dict[str, Any]:
    """Build FreeHand config.json payload (NEVER contains any API key or secret)."""
    strict_env = build_strict_env(
        data_dir,
        repo_root,
        session_dir,
        allowed_scopes=allowed_scopes,
        bridge_port=bridge_port,
        bridge_token=bridge_token,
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
    bridge_port: int | None = None,
    bridge_token: str | None = None,
    max_turns: int = DEFAULT_QA_MAX_TURNS,
    max_cost_usd: float = 1.0,
) -> fh_agent.Agent:
    """Initialize a pure single-`bash` vendored FreeHand Agent with read-only `CATALOG.md` and `qa_search.py`."""
    del on_graph_complete
    session_dir.mkdir(parents=True, exist_ok=True)
    (session_dir / ".tmp").mkdir(parents=True, exist_ok=True)
    shutil.copyfile(VENDORED_PROMPT_PATH, session_dir / "prompt.md")
    if allowed_scopes:
        write_session_catalog(data_dir, session_dir, allowed_scopes)
    write_qa_search_cli(session_dir)

    cfg = build_freehand_config(
        data_dir=data_dir,
        repo_root=repo_root,
        session_dir=session_dir,
        runtime_llm=runtime_llm,
        allowed_scopes=allowed_scopes,
        bridge_port=bridge_port,
        bridge_token=bridge_token,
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
) -> Iterator[str]:
    """Stream a user turn through vendored FreeHand single-bash Agent inside mandatory OS sandbox."""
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
        err_msg = "请至少锁定一个领域知识库范围后再发起问答（fail-closed）。"
        yield sse_frame("delta", {"text": err_msg})
        yield sse_frame("citations", {"citations": [], "draft_files": []})
        yield sse_frame(
            "done",
            {
                "session_id": session_id or "",
                "scopes": [],
                "scope_locked": True,
                "web_search_enabled": bool(web_search_enabled),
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
        web_search_enabled=web_search_enabled,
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
            "web_search_enabled": bool(web_search_enabled),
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
                "web_search_enabled": bool(web_search_enabled),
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
            web_search_enabled=web_search_enabled,
        )

    bridge: QaSearchLoopbackBridge | None = None
    bridge_port: int | None = None
    bridge_token: str | None = None
    if web_search_enabled:
        bridge = QaSearchLoopbackBridge(enabled=True, stub_mode=is_offline)
        bridge_port = bridge.start()
        bridge_token = bridge.token

    try:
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
        )
        reset_session_citations_file(sdir)

        if not agent.items:
            submit_text = (
                build_scopes_context_block(
                    effective_scopes, web_search_enabled=web_search_enabled
                )
                + user_text
            )
        else:
            toggle_note = (
                "[本轮联网补充开关：已开启 — 馆藏优先；馆藏未覆盖时可运行 `python3 qa_search.py search \"<关键词>\"` 或 `python3 qa_search.py fetch \"<url>\"`，并将外部引用写入 `./citations.json`]\n"
                if web_search_enabled
                else "[本轮联网补充开关：已关闭 — 100% 离线严守馆藏，禁止运行 `qa_search.py`；馆藏未涉及处请如实说明「当前所选领域的入库文献未涉及该内容」]\n"
            )
            submit_text = toggle_note + user_text

        before_meta = dict(agent.meta)
        start_turn_num = int(before_meta.get("turn") or 0)
        reminded_turns: set[int] = set()
        ev_queue: queue.Queue[str | object] = queue.Queue()
        tool_steps: list[dict[str, Any]] = []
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
                    active_tool.get("id")
                    or f"{tool_name}_{agent.meta.get('turn', 0)}_{tool_counter}"
                )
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
                step_rec = {
                    "id": call_id,
                    "tool": tool_name,
                    "command": cmd_summary,
                    "description": str(
                        args.get("description") or active_tool.get("description") or ""
                    ),
                    "status": "done",
                    "exit_code": rc,
                    "output": result_text,
                    "truncated": truncated,
                    "duration_ms": dur_ms,
                    "duration": round(dur_ms / 1000.0, 3),
                }
                tool_steps.append(step_rec)
                ev_queue.put(
                    sse_frame("tool_end", {k: v for k, v in step_rec.items() if k != "status"})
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

        answer_text = (
            summary.strip()
            if (status in ("replied", "done") and summary.strip())
            else ("".join(emitted_chunks).strip() or summary.strip())
        )

        tokens_in = int(agent.meta.get("input_tokens", 0)) - int(
            before_meta.get("input_tokens", 0)
        )
        tokens_out = int(agent.meta.get("output_tokens", 0)) - int(
            before_meta.get("output_tokens", 0)
        )
        cached_tokens = int(agent.meta.get("cached_tokens", 0)) - int(
            before_meta.get("cached_tokens", 0)
        )
        reasoning_tokens = int(agent.meta.get("reasoning_tokens", 0)) - int(
            before_meta.get("reasoning_tokens", 0)
        )
        bash_calls = int(agent.meta.get("bash_calls", 0)) - int(before_meta.get("bash_calls", 0))
        graph_calls = int(agent.meta.get("graph_calls", 0)) - int(
            before_meta.get("graph_calls", 0)
        )
        model_calls = int(agent.meta.get("model_calls", 0)) - int(
            before_meta.get("model_calls", 0)
        )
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
                    float(agent.meta.get("cost_usd", 0.0))
                    - float(before_meta.get("cost_usd", 0.0)),
                ),
                6,
            )
            if cost_known and not is_offline
            else None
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

        step_bash_count = sum(1 for s in tool_steps if s.get("tool") == "bash")
        step_graph_count = 0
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
        metrics["citation_verify_ms"] = citation_verify_ms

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
                "web_search_enabled": bool(web_search_enabled),
                "draft_files": [],
            },
            context_used_pct=metrics["context_used_pct"],
            web_search_enabled=web_search_enabled,
        )
        yield sse_frame("citations", {"citations": citations, "draft_files": []})
        yield sse_frame("metrics", metrics)
        yield sse_frame(
            "done",
            {
                "session_id": sid,
                "scopes": persisted_scopes,
                "scope_locked": True,
                "web_search_enabled": bool(web_search_enabled),
                "mode": mode_name,
                "refused": refused,
                "model": runtime_llm.model,
            },
        )
    finally:
        if bridge is not None:
            bridge.stop()
