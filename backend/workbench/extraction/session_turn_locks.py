"""Per-session extraction turn lock and cancellation registry for Builder sessions."""

from __future__ import annotations

import fcntl
import json
import os
from pathlib import Path
import threading
import time
from typing import Any

from workbench.extraction.job_prompts_and_stub import ExtractionLockConflictError
from workbench.extraction.review_bridge import ExtractionLoopbackBridge
from workbench.qa_engine.freehand_runtime import agent as fh_agent


class SessionTurnLockCoordinator:
    """Thread-safe per-session turn lock, pending slot reservation, and scoped cancellation registry."""

    def __init__(self, mutex: threading.Lock) -> None:
        self._mutex = mutex
        self._turns: dict[tuple[str, str], dict[str, Any]] = {}

    @staticmethod
    def lock_path(data_dir: Path, session_id: str) -> Path:
        return data_dir.resolve() / ".workbench" / "extraction_sessions" / session_id / ".turn.lock"

    def preregister(
        self,
        data_dir: Path,
        session_id: str,
        turn_id: str,
        lock_meta: dict[str, Any],
    ) -> None:
        key = (str(data_dir.resolve()), session_id)
        with self._mutex:
            existing = self._turns.get(key)
            if existing is not None:
                raise ExtractionLockConflictError(json.loads(json.dumps(existing["snapshot"])))
            self._turns[key] = {
                "turn_id": turn_id,
                "lock_id": turn_id,
                "pending": True,
                "fd": None,
                "lock_path": None,
                "snapshot": json.loads(json.dumps(lock_meta)),
                "agent": None,
                "bridge": None,
                "thread": None,
                "cancel_event": threading.Event(),
            }

    def acquire(
        self,
        data_dir: Path,
        lock_meta: dict[str, Any],
        *,
        turn_id: str | None = None,
    ) -> None:
        sid = str(lock_meta.get("session_id") or lock_meta.get("job_id") or "").strip()
        if not sid:
            raise ValueError("session_id is required for session turn lock")
        effective_tid = turn_id or str(lock_meta["job_id"])
        key = (str(data_dir.resolve()), sid)
        lpath = self.lock_path(data_dir, sid)
        with self._mutex:
            existing = self._turns.get(key)
            upgrading_pending = bool(
                existing is not None
                and existing.get("pending")
                and existing.get("turn_id") == effective_tid
            )
            if existing is not None and not upgrading_pending:
                raise ExtractionLockConflictError(json.loads(json.dumps(existing["snapshot"])))
            preserved_cancel = (
                existing["cancel_event"] if upgrading_pending and existing is not None else threading.Event()
            )

            lpath.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(str(lpath), os.O_CREAT | os.O_RDWR, 0o600)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                os.close(fd)
                running: dict[str, Any] = {}
                try:
                    raw = lpath.read_text(encoding="utf-8").strip()
                    if raw:
                        parsed = json.loads(raw)
                        if isinstance(parsed, dict):
                            running = parsed
                except Exception:  # noqa: BLE001
                    pass
                if not running:
                    running = {
                        "job_id": f"{sid}-locked",
                        "session_id": sid,
                        "domain_id": lock_meta.get("domain_id", "unknown"),
                        "topic": "当前会话正在执行建本体轮次",
                        "stage": "running",
                    }
                raise ExtractionLockConflictError(running) from exc

            snap = json.loads(json.dumps(lock_meta))
            os.ftruncate(fd, 0)
            os.lseek(fd, 0, os.SEEK_SET)
            os.write(fd, (json.dumps(snap, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
            os.fsync(fd)

            self._turns[key] = {
                "turn_id": effective_tid,
                "lock_id": str(lock_meta["job_id"]),
                "pending": False,
                "fd": fd,
                "lock_path": lpath,
                "snapshot": snap,
                "agent": None,
                "bridge": None,
                "thread": threading.current_thread(),
                "cancel_event": preserved_cancel,
            }

    def update_stage(self, lock_id: str, *, stage: str, stage_label: str) -> None:
        with self._mutex:
            for entry in self._turns.values():
                if entry.get("lock_id") == lock_id:
                    entry["snapshot"]["stage"] = stage
                    entry["snapshot"]["stage_label"] = stage_label
                    return

    def register_handles(
        self,
        data_dir: Path,
        session_id: str,
        lock_id: str,
        *,
        agent: fh_agent.Agent | None = None,
        bridge: ExtractionLoopbackBridge | None = None,
    ) -> None:
        key = (str(data_dir.resolve()), session_id)
        already_cancelled = False
        with self._mutex:
            entry = self._turns.get(key)
            if entry is not None and entry.get("lock_id") == lock_id:
                if agent is not None:
                    entry["agent"] = agent
                if bridge is not None:
                    entry["bridge"] = bridge
                cancel_ev = entry.get("cancel_event")
                already_cancelled = bool(cancel_ev and cancel_ev.is_set())
        if already_cancelled:
            self._signal_handles(agent, bridge)

    @staticmethod
    def _signal_handles(
        agent: fh_agent.Agent | None,
        bridge: ExtractionLoopbackBridge | None,
    ) -> None:
        if agent is not None:
            try:
                agent.cancel()
            except Exception:  # noqa: BLE001
                pass
        if bridge is not None:
            try:
                bridge.stop()
            except Exception:  # noqa: BLE001
                pass

    def is_cancelled(
        self,
        data_dir: Path,
        session_id: str,
        *,
        turn_id: str | None = None,
    ) -> bool:
        key = (str(data_dir.resolve()), session_id)
        with self._mutex:
            entry = self._turns.get(key)
            if entry is None:
                return False
            if turn_id is not None and entry.get("turn_id") != turn_id:
                return False
            cancel_ev = entry.get("cancel_event")
            return bool(cancel_ev and cancel_ev.is_set())

    def is_active(self, data_dir: Path, session_id: str) -> bool:
        key = (str(data_dir.resolve()), session_id)
        with self._mutex:
            return key in self._turns

    def get_active(self, data_dir: Path, session_id: str) -> dict[str, Any] | None:
        key = (str(data_dir.resolve()), session_id)
        with self._mutex:
            entry = self._turns.get(key)
            if entry is not None:
                return json.loads(json.dumps(entry["snapshot"]))
        return None

    def cancel(
        self,
        data_dir: Path,
        session_id: str,
        *,
        wait_timeout: float = 0.0,
    ) -> bool:
        key = (str(data_dir.resolve()), session_id)
        with self._mutex:
            entry = self._turns.get(key)
            if entry is None:
                return False
            target_tid = entry.get("turn_id")
            cancel_ev = entry.get("cancel_event")
            agent = entry.get("agent")
            bridge = entry.get("bridge")
            worker_thread = entry.get("thread")
        if cancel_ev is not None:
            cancel_ev.set()
        self._signal_handles(agent, bridge)
        if wait_timeout > 0.0:
            deadline = time.monotonic() + wait_timeout
            if (
                isinstance(worker_thread, threading.Thread)
                and worker_thread.is_alive()
                and worker_thread is not threading.current_thread()
            ):
                worker_thread.join(timeout=max(0.0, deadline - time.monotonic()))
            while time.monotonic() < deadline:
                with self._mutex:
                    cur = self._turns.get(key)
                    if cur is None or cur.get("turn_id") != target_tid:
                        break
                    cur_agent = cur.get("agent")
                    cur_bridge = cur.get("bridge")
                self._signal_handles(cur_agent, cur_bridge)
                time.sleep(0.025)
        return True

    def release(self, lock_id: str) -> None:
        entry: dict[str, Any] | None = None
        with self._mutex:
            target_key = None
            for k, v in self._turns.items():
                if v.get("lock_id") == lock_id:
                    target_key = k
                    break
            if target_key is not None:
                entry = self._turns.pop(target_key, None)
        if entry is None:
            return
        fd = entry.get("fd")
        lpath = entry.get("lock_path")
        if fd is not None:
            try:
                os.ftruncate(fd, 0)
                fcntl.flock(fd, fcntl.LOCK_UN)
            except OSError:
                pass
            finally:
                try:
                    os.close(fd)
                except OSError:
                    pass
        if isinstance(lpath, Path):
            try:
                lpath.unlink(missing_ok=True)
            except OSError:
                pass
