"""Thread-safe active QA turn cancellation registry for explicit /cancel and disconnect cleanup."""

from __future__ import annotations

import logging
from pathlib import Path
import threading
import time
from typing import Any

from workbench.qa_engine.offline_bash import approx_tokens, compute_turn_metrics
from workbench.qa_engine.sessions import save_session_turn

logger = logging.getLogger(__name__)
_CANCEL_LOCK = threading.Lock()
_ACTIVE_QA_CANCEL_ENTRIES: dict[tuple[str, str], tuple[threading.Event, list[Any]]] = {}


def _registry_key(data_dir: Path, session_id: str) -> tuple[str, str]:
    return (str(data_dir.resolve()), str(session_id or "").strip())


def register_active_qa_turn(
    data_dir: Path,
    session_id: str,
    cancel_event: threading.Event,
) -> None:
    """Register an active QA streaming turn so /cancel can signal it."""
    key = _registry_key(data_dir, session_id)
    with _CANCEL_LOCK:
        _ACTIVE_QA_CANCEL_ENTRIES[key] = (cancel_event, [])


def attach_active_qa_agent(
    data_dir: Path,
    session_id: str,
    cancel_event: threading.Event,
    agent: Any,
) -> None:
    """Bind the live FreeHand agent instance to the currently registered turn."""
    key = _registry_key(data_dir, session_id)
    with _CANCEL_LOCK:
        entry = _ACTIVE_QA_CANCEL_ENTRIES.get(key)
        if entry is not None and entry[0] is cancel_event:
            entry[1].clear()
            entry[1].append(agent)
            if cancel_event.is_set():
                try:
                    agent.cancel()
                except Exception:  # noqa: BLE001
                    logger.warning("Failed to cancel active QA agent for session %s", session_id, exc_info=True)


def unregister_active_qa_turn(
    data_dir: Path,
    session_id: str,
    cancel_event: threading.Event,
) -> None:
    """Remove the turn entry only if still owned by `cancel_event`."""
    key = _registry_key(data_dir, session_id)
    with _CANCEL_LOCK:
        entry = _ACTIVE_QA_CANCEL_ENTRIES.get(key)
        if entry is not None and entry[0] is cancel_event:
            _ACTIVE_QA_CANCEL_ENTRIES.pop(key, None)


def request_cancel_qa_session(data_dir: Path, session_id: str) -> bool:
    """Signal cancellation for an in-flight QA turn and invoke `agent.cancel()` if attached."""
    key = _registry_key(data_dir, session_id)
    with _CANCEL_LOCK:
        entry = _ACTIVE_QA_CANCEL_ENTRIES.get(key)
        if entry is None:
            return False
        cancel_event, agent_ref = entry
        cancel_event.set()
        agent = agent_ref[0] if agent_ref else None
    if agent is not None:
        try:
            agent.cancel()
        except Exception:  # noqa: BLE001
            logger.warning("Failed to cancel active QA agent for session %s", session_id, exc_info=True)
    return True


def finalize_aborted_qa_turn(
    *,
    data_dir: Path,
    session_id: str,
    persisted_scopes: list[dict[str, str]],
    user_text: str,
    submit_text: str,
    emitted_chunks: list[str],
    tool_steps: list[dict[str, Any]],
    trace_steps: list[dict[str, Any]],
    active_tool: dict[str, Any],
    runtime_llm: Any,
    started: float,
    turn_num: int,
    web_search_enabled: bool,
    persist: bool,
) -> tuple[str, dict[str, Any]]:
    """Mark running tool steps aborted, optionally persist partial turn, and return (text, metrics)."""
    for st in tool_steps:
        if st.get("status") == "running":
            st["status"] = "aborted"
    if active_tool.get("id") and not active_tool.get("completed"):
        ab_step = {
            "id": str(active_tool["id"]),
            "tool": str(active_tool.get("tool") or "bash"),
            "command": str(active_tool.get("command") or ""),
            "description": str(active_tool.get("description") or ""),
            "status": "aborted",
            "exit_code": -1,
            "output": "",
            "truncated": False,
            "duration_ms": int(
                round((time.monotonic() - float(active_tool.get("t0") or time.monotonic())) * 1000)
            ),
            "duration": 0.0,
        }
        if not any(s.get("id") == ab_step["id"] for s in tool_steps):
            tool_steps.append(ab_step)
        tr = active_tool.get("trace_step")
        if isinstance(tr, dict):
            tr_copy = {**tr, "status": "aborted"}
            if not any(t.get("step") == tr_copy.get("step") for t in trace_steps):
                trace_steps.append(tr_copy)
    partial = "".join(emitted_chunks).strip()
    stop_msg = "本轮知识问答已停止生成。"
    ab_answer = f"{partial}\n\n{stop_msg}" if partial else stop_msg
    ab_metrics = compute_turn_metrics(
        tokens_in=max(approx_tokens(submit_text), 1),
        tokens_out=approx_tokens(ab_answer),
        context_tokens=approx_tokens(submit_text) + approx_tokens(ab_answer),
        runtime_llm=runtime_llm,
        elapsed_sec=time.monotonic() - started,
        bash_calls=sum(1 for s in tool_steps if s.get("tool") == "bash"),
        graph_calls=0,
        turn=turn_num,
        model_calls=0,
        cost_usd=None,
    )
    if persist:
        save_session_turn(
            data_dir,
            session_id,
            scopes=persisted_scopes,
            user_text=user_text,
            assistant_record={
                "id": f"a_{int(time.time() * 1000)}",
                "content": ab_answer,
                "tools": tool_steps,
                "trace_steps": trace_steps,
                "citations": [],
                "metrics": ab_metrics,
                "refused": False,
                "mode": "aborted",
                "model": runtime_llm.model,
                "web_search_enabled": bool(web_search_enabled),
                "draft_files": [],
            },
            context_used_pct=ab_metrics["context_used_pct"],
            web_search_enabled=web_search_enabled,
        )
    return ab_answer, ab_metrics
