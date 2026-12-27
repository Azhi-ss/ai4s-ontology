"""Thread-safe active QA turn cancellation registry for explicit /cancel and disconnect cleanup."""

from __future__ import annotations

from collections import OrderedDict
import logging
from pathlib import Path
import threading
import time
from typing import Any

from workbench.qa_engine.offline_bash import approx_tokens, compute_turn_metrics
from workbench.qa_engine.sessions import QaSessionDeletedError, save_session_turn

logger = logging.getLogger(__name__)
_CANCEL_LOCK = threading.Lock()
_CANCEL_COND = threading.Condition(_CANCEL_LOCK)
_ACTIVE_QA_CANCEL_ENTRIES: dict[tuple[str, str], list[tuple[threading.Event, list[Any]]]] = {}
_DELETED_QA_TOMBSTONES: OrderedDict[tuple[str, str], float] = OrderedDict()
_MAX_DELETED_TOMBSTONES = 8192


def _registry_key(data_dir: Path, session_id: str) -> tuple[str, str]:
    return (str(data_dir.resolve()), str(session_id or "").strip())


def _record_tombstone_locked(key: tuple[str, str]) -> None:
    _DELETED_QA_TOMBSTONES[key] = time.monotonic()
    _DELETED_QA_TOMBSTONES.move_to_end(key)
    while len(_DELETED_QA_TOMBSTONES) > _MAX_DELETED_TOMBSTONES:
        _DELETED_QA_TOMBSTONES.popitem(last=False)


def mark_qa_session_deleted(data_dir: Path, session_id: str) -> None:
    """Permanently record a deletion tombstone so in-flight or late streams cannot resurrect this session."""
    key = _registry_key(data_dir, session_id)
    with _CANCEL_LOCK:
        _record_tombstone_locked(key)


def is_qa_session_deleted(data_dir: Path, session_id: str) -> bool:
    """Return True if `session_id` has been tombstoned for deletion."""
    key = _registry_key(data_dir, session_id)
    with _CANCEL_LOCK:
        return key in _DELETED_QA_TOMBSTONES


def preregister_active_qa_turn(
    data_dir: Path,
    session_id: str,
    cancel_event: threading.Event | None = None,
) -> threading.Event:
    """Atomically verify `session_id` is not deleted and pre-register an active turn slot before disk writes."""
    key = _registry_key(data_dir, session_id)
    ev = cancel_event if cancel_event is not None else threading.Event()
    with _CANCEL_LOCK:
        if key in _DELETED_QA_TOMBSTONES:
            ev.set()
            raise QaSessionDeletedError(f"QA 会话 '{session_id}' 已被删除，拒绝启动或写盘。")
        slots = _ACTIVE_QA_CANCEL_ENTRIES.setdefault(key, [])
        if not any(slot[0] is ev for slot in slots):
            slots.append((ev, []))
    return ev


def register_active_qa_turn(
    data_dir: Path,
    session_id: str,
    cancel_event: threading.Event,
) -> None:
    """Register an active QA streaming turn so /cancel and delete can signal it; fails closed if tombstoned."""
    preregister_active_qa_turn(data_dir, session_id, cancel_event)


def attach_active_qa_agent(
    data_dir: Path,
    session_id: str,
    cancel_event: threading.Event,
    agent: Any,
) -> None:
    """Bind the live FreeHand agent instance to the currently registered turn."""
    key = _registry_key(data_dir, session_id)
    should_cancel = False
    with _CANCEL_LOCK:
        for ev, agent_ref in _ACTIVE_QA_CANCEL_ENTRIES.get(key, []):
            if ev is cancel_event:
                agent_ref.clear()
                agent_ref.append(agent)
                should_cancel = ev.is_set() or (key in _DELETED_QA_TOMBSTONES)
                break
    if should_cancel:
        try:
            agent.cancel()
        except Exception:  # noqa: BLE001
            logger.warning("Failed to cancel active QA agent for session %s", session_id, exc_info=True)


def unregister_active_qa_turn(
    data_dir: Path,
    session_id: str,
    cancel_event: threading.Event,
) -> None:
    """Remove only the slot owned by `cancel_event` and wake any deleter waiting on this session."""
    key = _registry_key(data_dir, session_id)
    with _CANCEL_LOCK:
        slots = _ACTIVE_QA_CANCEL_ENTRIES.get(key)
        if not slots:
            return
        remaining = [slot for slot in slots if slot[0] is not cancel_event]
        if len(remaining) != len(slots):
            if remaining:
                _ACTIVE_QA_CANCEL_ENTRIES[key] = remaining
            else:
                _ACTIVE_QA_CANCEL_ENTRIES.pop(key, None)
            _CANCEL_COND.notify_all()


def cancel_and_wait_qa_session_for_delete(
    data_dir: Path,
    session_id: str,
    *,
    timeout: float = 3.0,
) -> bool:
    """Mark permanent deletion tombstone, cancel all active/pre-registered slots, and wait until all exit."""
    key = _registry_key(data_dir, session_id)
    agents: list[Any] = []
    with _CANCEL_LOCK:
        _record_tombstone_locked(key)
        for ev, agent_ref in _ACTIVE_QA_CANCEL_ENTRIES.get(key, []):
            ev.set()
            if agent_ref:
                agents.append(agent_ref[0])
    for agent in agents:
        try:
            agent.cancel()
        except Exception:  # noqa: BLE001
            logger.warning("Failed to cancel active QA agent during delete for %s", session_id, exc_info=True)
    deadline = time.monotonic() + max(0.0, float(timeout))
    with _CANCEL_LOCK:
        while key in _ACTIVE_QA_CANCEL_ENTRIES:
            rem = deadline - time.monotonic()
            if rem <= 0:
                return False
            _CANCEL_COND.wait(timeout=min(rem, 0.25))
    return True


def request_cancel_qa_session(data_dir: Path, session_id: str) -> bool:
    """Signal cancellation for in-flight QA turns and invoke `agent.cancel()` if attached."""
    key = _registry_key(data_dir, session_id)
    agents: list[Any] = []
    with _CANCEL_LOCK:
        slots = _ACTIVE_QA_CANCEL_ENTRIES.get(key)
        if not slots:
            return False
        for ev, agent_ref in slots:
            ev.set()
            if agent_ref:
                agents.append(agent_ref[0])
    for agent in agents:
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
    if persist and not is_qa_session_deleted(data_dir, session_id):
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
