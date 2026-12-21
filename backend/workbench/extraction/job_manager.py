"""Single-instance mutex lock and asynchronous FreeHand online ontology extraction job manager (EXTRACTION-SPEC §6, §8)."""

from __future__ import annotations

import fcntl
import json
import os
from pathlib import Path
import re
import threading
from typing import Any
import uuid


from workbench.actor import ActorContext
from workbench.extraction.literature_service import validate_domain_slug
from workbench.extraction.review_bridge import ExtractionLoopbackBridge
from workbench.governance.store import (
    list_release_versions,
    read_domain_meta,
    read_literature_manifest,
    read_release_bundle,
    utc_now_iso,
)
from workbench.plugin_host.bundle_importer import build_empty_baseline_bundle
from workbench.qa_engine.freehand_runtime import agent as fh_agent
from workbench.extraction.job_prompts_and_stub import (
    SANDBOX_CLI_SRC,
    STAGE_LABELS,
    ExtractionLockConflictError,
    ExtractionMode,
    _build_stub_draft_payload,
    _extract_clean_verbatim_quotes_from_workspace,
    _prepare_freehand_extraction_agent,
    _truthy_env,
    build_cold_start_first_message,
    build_extraction_request_extra,
    build_incremental_first_message,
    resolve_extraction_llm,
)
from workbench.extraction.job_worker import run_extraction_job_worker


class ExtractionJobManager:
    """Process-wide coordinator enforcing the global single-instance mutex lock (`.workbench/extraction.lock`)."""

    def __init__(self) -> None:
        self._mutex = threading.Lock()
        self._active_job_id: str | None = None
        self._active_data_dir: Path | None = None
        self._lock_fd: int | None = None
        self._cancel_event: threading.Event | None = None
        self._active_agent: fh_agent.Agent | None = None
        self._active_bridge: ExtractionLoopbackBridge | None = None
        self._active_snapshot: dict[str, Any] | None = None
        self._worker_thread: threading.Thread | None = None
        self._session_turns: dict[tuple[str, str], dict[str, Any]] = {}

    @staticmethod
    def _jobs_root(data_dir: Path) -> Path:
        return data_dir / ".workbench" / "extraction_jobs"

    @staticmethod
    def _job_dir(data_dir: Path, job_id: str) -> Path:
        if not re.fullmatch(r"[A-Za-z0-9_-]{4,64}", job_id or ""):
            raise ValueError(f"非法任务 ID: {job_id!r}")
        return ExtractionJobManager._jobs_root(data_dir) / job_id

    @staticmethod
    def _lock_file_path(data_dir: Path) -> Path:
        return data_dir / ".workbench" / "extraction.lock"

    def _write_job_state(self, data_dir: Path, job_doc: dict[str, Any]) -> None:
        jdir = self._job_dir(data_dir, str(job_doc["job_id"]))
        jdir.mkdir(parents=True, exist_ok=True)
        jfile = jdir / "job.json"
        tmp = jfile.with_suffix(".json.tmp")
        tmp.write_text(
            json.dumps(job_doc, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        tmp.replace(jfile)

    def _read_lock_metadata(self, data_dir: Path) -> dict[str, Any]:
        lpath = self._lock_file_path(data_dir)
        if lpath.is_file():
            try:
                raw = lpath.read_text(encoding="utf-8").strip()
                if raw:
                    data = json.loads(raw)
                    if isinstance(data, dict):
                        return data
            except Exception:  # noqa: BLE001
                pass
        return {}

    def _acquire_global_lock(self, data_dir: Path, job_meta: dict[str, Any]) -> None:
        """Acquire both in-process mutex and non-blocking OS `flock` on `.workbench/extraction.lock`."""
        with self._mutex:
            if self._active_job_id is not None and self._active_snapshot is not None:
                raise ExtractionLockConflictError(dict(self._active_snapshot))

            lpath = self._lock_file_path(data_dir)
            lpath.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(str(lpath), os.O_CREAT | os.O_RDWR, 0o600)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                os.close(fd)
                running = self._read_lock_metadata(data_dir) or {
                    "job_id": "external-locked-job",
                    "domain_id": "unknown",
                    "topic": "另一进程正在执行在线抽取任务",
                    "stage": "running",
                }
                raise ExtractionLockConflictError(running) from exc

            lock_payload = {
                "job_id": job_meta["job_id"],
                "session_id": job_meta.get("session_id"),
                "domain_id": job_meta["domain_id"],
                "domain_name": job_meta["domain_name"],
                "mode": job_meta["mode"],
                "topic": job_meta["topic"],
                "stage": job_meta["stage"],
                "stage_label": job_meta.get("stage_label"),
                "proposed_by": job_meta.get("proposed_by", ""),
                "pid": os.getpid(),
                "started_at": job_meta["created_at"],
            }
            os.ftruncate(fd, 0)
            os.lseek(fd, 0, os.SEEK_SET)
            os.write(fd, (json.dumps(lock_payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
            os.fsync(fd)

            self._lock_fd = fd
            self._active_job_id = str(job_meta["job_id"])
            self._active_data_dir = data_dir.resolve()
            self._cancel_event = threading.Event()
            self._active_snapshot = json.loads(json.dumps(job_meta))

    def _release_global_lock(self, job_id: str) -> None:
        with self._mutex:
            if self._active_job_id != job_id:
                return
            fd = self._lock_fd
            data_dir = self._active_data_dir
            self._lock_fd = None
            self._active_job_id = None
            self._active_data_dir = None
            self._cancel_event = None
            self._active_agent = None
            self._active_bridge = None
            self._active_snapshot = None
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
            if data_dir is not None:
                lpath = self._lock_file_path(data_dir)
                try:
                    lpath.unlink(missing_ok=True)
                except OSError:
                    pass

    @staticmethod
    def _session_turn_lock_path(data_dir: Path, session_id: str) -> Path:
        return data_dir.resolve() / ".workbench" / "extraction_sessions" / session_id / ".turn.lock"

    def acquire_external_turn_lock(self, data_dir: Path, lock_meta: dict[str, Any]) -> None:
        """Acquire a per-session extraction turn lock (allowing concurrent distinct sessions; 409 on same-session conflict)."""
        sid = str(lock_meta.get("session_id") or lock_meta.get("job_id") or "").strip()
        if not sid:
            raise ValueError("session_id is required for session turn lock")
        key = (str(data_dir.resolve()), sid)
        lpath = self._session_turn_lock_path(data_dir, sid)
        with self._mutex:
            existing = self._session_turns.get(key)
            if existing is not None:
                raise ExtractionLockConflictError(json.loads(json.dumps(existing["snapshot"])))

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

            self._session_turns[key] = {
                "lock_id": str(lock_meta["job_id"]),
                "fd": fd,
                "lock_path": lpath,
                "snapshot": snap,
                "agent": None,
                "bridge": None,
                "cancel_event": threading.Event(),
            }

    def update_external_turn_lock(
        self,
        data_dir: Path,
        lock_id: str,
        *,
        stage: str,
        stage_label: str,
    ) -> None:
        """Update active stage metadata on the held per-session extraction lock."""
        with self._mutex:
            for entry in self._session_turns.values():
                if entry.get("lock_id") == lock_id:
                    entry["snapshot"]["stage"] = stage
                    entry["snapshot"]["stage_label"] = stage_label
                    return

    def register_session_turn_handles(
        self,
        data_dir: Path,
        session_id: str,
        lock_id: str,
        *,
        agent: fh_agent.Agent | None = None,
        bridge: ExtractionLoopbackBridge | None = None,
    ) -> None:
        """Attach live FreeHand agent and loopback bridge handles for per-session cancellation."""
        key = (str(data_dir.resolve()), session_id)
        with self._mutex:
            entry = self._session_turns.get(key)
            if entry is not None and entry.get("lock_id") == lock_id:
                if agent is not None:
                    entry["agent"] = agent
                if bridge is not None:
                    entry["bridge"] = bridge

    def get_active_session_turn(self, data_dir: Path, session_id: str) -> dict[str, Any] | None:
        """Return active turn metadata for a specific Builder session, or None."""
        key = (str(data_dir.resolve()), session_id)
        with self._mutex:
            entry = self._session_turns.get(key)
            if entry is not None:
                return json.loads(json.dumps(entry["snapshot"]))
        return None

    def cancel_session_turn(self, data_dir: Path, session_id: str) -> bool:
        """Cancel only the specified Builder session's active turn without affecting other sessions."""
        key = (str(data_dir.resolve()), session_id)
        with self._mutex:
            entry = self._session_turns.get(key)
            if entry is None:
                return False
            cancel_ev = entry.get("cancel_event")
            agent = entry.get("agent")
            bridge = entry.get("bridge")
        if cancel_ev is not None:
            cancel_ev.set()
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
        return True

    def release_external_turn_lock(self, lock_id: str) -> None:
        """Release the per-session extraction turn lock held by `lock_id`."""
        entry: dict[str, Any] | None = None
        with self._mutex:
            target_key = None
            for k, v in self._session_turns.items():
                if v.get("lock_id") == lock_id:
                    target_key = k
                    break
            if target_key is not None:
                entry = self._session_turns.pop(target_key, None)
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

    def get_active_job_summary(self, data_dir: Path) -> dict[str, Any] | None:
        with self._mutex:
            if self._active_snapshot is not None:
                return json.loads(json.dumps(self._active_snapshot))
        lpath = self._lock_file_path(data_dir)
        if not lpath.is_file():
            return None
        # Probe OS flock to detect and clean up stale lock metadata after an unclean SIGKILL
        try:
            fd = os.open(str(lpath), os.O_RDWR)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                meta = self._read_lock_metadata(data_dir)
                return meta if meta.get("job_id") else None
            else:
                try:
                    os.ftruncate(fd, 0)
                    fcntl.flock(fd, fcntl.LOCK_UN)
                except OSError:
                    pass
                lpath.unlink(missing_ok=True)
                return None
            finally:
                try:
                    os.close(fd)
                except OSError:
                    pass
        except OSError:
            return None

    def get_job(self, data_dir: Path, job_id: str) -> dict[str, Any]:
        with self._mutex:
            if self._active_job_id == job_id and self._active_snapshot is not None:
                return json.loads(json.dumps(self._active_snapshot))
        jfile = self._job_dir(data_dir, job_id) / "job.json"
        if not jfile.is_file():
            raise FileNotFoundError(f"未找到抽取任务：{job_id}")
        return json.loads(jfile.read_text(encoding="utf-8"))

    def list_jobs(
        self,
        data_dir: Path,
        domain_id: str | None = None,
        limit: int = 25,
        owner_key: str | None = None,
    ) -> list[dict[str, Any]]:
        root = self._jobs_root(data_dir)
        jobs: list[dict[str, Any]] = []
        active_snap: dict[str, Any] | None = None
        with self._mutex:
            if self._active_snapshot is not None and (
                self._active_data_dir is None or self._active_data_dir == data_dir.resolve()
            ):
                active_snap = json.loads(json.dumps(self._active_snapshot))

        if root.is_dir():
            for entry in root.iterdir():
                jfile = entry / "job.json"
                if entry.is_dir() and jfile.is_file():
                    try:
                        doc = json.loads(jfile.read_text(encoding="utf-8"))
                        if active_snap and doc.get("job_id") == active_snap.get("job_id"):
                            doc = active_snap
                        if domain_id and doc.get("domain_id") != domain_id:
                            continue
                        if owner_key is not None:
                            doc_owner = str(doc.get("owner_key") or doc.get("proposed_by") or "").strip()
                            if not doc_owner or doc_owner != owner_key:
                                continue
                        jobs.append(doc)
                    except Exception:  # noqa: BLE001
                        continue
        if active_snap and not any(j.get("job_id") == active_snap.get("job_id") for j in jobs):
            snap_owner = str(active_snap.get("owner_key") or active_snap.get("proposed_by") or "").strip()
            if (not domain_id or active_snap.get("domain_id") == domain_id) and (
                owner_key is None or (snap_owner and snap_owner == owner_key)
            ):
                jobs.append(active_snap)
        jobs.sort(key=lambda d: str(d.get("created_at") or ""), reverse=True)
        return jobs[: max(1, min(limit, 100))]

    def cancel_job(self, data_dir: Path, job_id: str) -> dict[str, Any]:
        """Cancel a running extraction job and ensure the global mutex lock is released."""
        worker: threading.Thread | None = None
        with self._mutex:
            is_active = self._active_job_id == job_id
            if is_active:
                if self._cancel_event is not None:
                    self._cancel_event.set()
                if self._active_agent is not None:
                    try:
                        self._active_agent.cancel()
                    except Exception:  # noqa: BLE001
                        pass
                if self._active_bridge is not None:
                    try:
                        self._active_bridge.stop()
                    except Exception:  # noqa: BLE001
                        pass
                worker = self._worker_thread

        if not is_active:
            doc = self.get_job(data_dir, job_id)
            return doc

        if worker is not None and worker.is_alive():
            worker.join(timeout=5.0)

        if worker is None or not worker.is_alive():
            self._release_global_lock(job_id)
        try:
            doc = self.get_job(data_dir, job_id)
        except FileNotFoundError:
            doc = {"job_id": job_id}
        if doc.get("status") in ("queued", "running"):
            now = utc_now_iso()
            doc["status"] = "cancelled"
            doc["stage"] = "cancelled"
            doc["stage_label"] = STAGE_LABELS["cancelled"]
            doc["finished_at"] = now
            doc.setdefault("progress_logs", []).append(
                f"[{now}] 用户已取消任务并释放全局抽取互斥锁。"
            )
            self._write_job_state(data_dir, doc)
        return doc

    def start_job(
        self,
        *,
        data_dir: Path,
        corpus_dir: Path,
        repo_root: Path,
        actor: ActorContext,
        mode: ExtractionMode,
        domain_id: str,
        domain_name: str | None = None,
        baseline_version: str | None = None,
        topic: str,
        scope_boundary: str = "",
        selected_source_ids: list[str] | None = None,
        selected_search_candidates: list[dict[str, Any]] | None = None,
        allow_auto_search: bool = True,
        draft_label: str | None = None,
        stub_mode: bool = False,
        stub_delay_ms: int | None = None,
    ) -> dict[str, Any]:
        """Validate inputs, acquire global single-instance mutex lock (or raise 409), and launch worker thread."""
        did = validate_domain_slug(domain_id)
        clean_topic = (topic or "").strip()
        if not clean_topic:
            raise ValueError("抽取议题（topic）不能为空。")

        use_stub = bool(stub_mode or _truthy_env("ONTOLOGY_LLM_OFFLINE"))
        effective_delay_ms = (
            int(stub_delay_ms)
            if stub_delay_ms is not None
            else (1200 if use_stub else 0)
        )

        if mode == "incremental":
            try:
                meta = read_domain_meta(data_dir, did)
            except FileNotFoundError as exc:
                raise FileNotFoundError(
                    f"增量抽取目标领域 {did!r} 不存在；若需新建领域请切换为冷启动（cold_start）模式。"
                ) from exc
            resolved_bver = (baseline_version or "").strip() or str(meta.get("head_version") or "")
            if meta.get("is_cold_start_draft") is True or resolved_bver == "0.0.0":
                raise ValueError(
                    f"领域 {did!r} 尚处于未批准发版的冷启动草稿态（0.0.0），请先批准发版或继续使用「新领域从零冷启动建本体」模式。"
                )
            baseline_bundle = read_release_bundle(data_dir, did, resolved_bver)
            resolved_dname = str(meta.get("display_name") or baseline_bundle.domain_name or did)
            effective_label = (draft_label or "").strip() or "V0.2"
        elif mode == "cold_start":
            existing_versions = [
                v for v in list_release_versions(data_dir, did) if v != "0.0.0"
            ]
            if existing_versions:
                raise ValueError(
                    f"领域 {did!r} 已存在正式发布版本 {existing_versions[-1]!r}，请改用「已有领域增量抽取」模式。"
                )
            resolved_dname = (domain_name or "").strip() or did
            resolved_bver = "0.0.0"
            baseline_bundle = build_empty_baseline_bundle(did, resolved_dname, "0.0.0")
            effective_label = (draft_label or "").strip() or "V0.1"
        else:
            raise ValueError(f"不支持的抽取模式：{mode!r}")

        sel_sids = [s.strip() for s in (selected_source_ids or []) if s and s.strip()]
        sel_cands = [c for c in (selected_search_candidates or []) if isinstance(c, dict)]
        if not sel_sids and not sel_cands and not allow_auto_search:
            raise ValueError(
                "未勾选任何库内或检索文献且已关闭 Agent 自主搜网：请至少勾选 1 篇可读文献，或允许 Agent 自主按 Skill 搜网拉文。"
            )

        domain_manifest = read_literature_manifest(data_dir, did)
        if sel_sids and domain_manifest is not None:
            by_sid = domain_manifest.entry_by_source_id_map()
            for sid in sel_sids:
                ent = by_sid.get(sid)
                if ent is None:
                    raise ValueError(f"所选文献 {sid!r} 不在领域 {did!r} 的文献清单中。")
                if ent.inclusion_status != "included":
                    raise ValueError(
                        f"所选文献 {sid!r} 状态为 {ent.inclusion_status!r}，禁止用于本体建模取证。"
                    )
                if not ent.readable or not ent.parsed_rel_path:
                    raise ValueError(
                        f"所选文献 {sid!r} 为不可读扫描件（unreadable_scan），无法提供逐字原文引句，请取消勾选该扫描件。"
                    )

        now = utc_now_iso()
        job_id = f"ext-{uuid.uuid4().hex[:10]}"
        job_doc: dict[str, Any] = {
            "job_id": job_id,
            "mode": mode,
            "stub_mode": use_stub,
            "domain_id": did,
            "domain_name": resolved_dname,
            "baseline_version": resolved_bver,
            "draft_label": effective_label,
            "topic": clean_topic,
            "scope_boundary": (scope_boundary or "").strip(),
            "allow_auto_search": bool(allow_auto_search),
            "selected_source_ids": sel_sids,
            "selected_search_candidates_count": len(sel_cands),
            "proposed_by": actor.name,
            "owner_key": actor.owner_key,
            "status": "running",
            "stage": "initializing",
            "stage_label": STAGE_LABELS["initializing"],
            "progress_logs": [
                f"[{now}] 已获取全局抽取互斥锁，启动 {('新领域冷启动' if mode == 'cold_start' else '增量建本体')} 任务 ({job_id})。"
            ],
            "searched_queries": [],
            "fetched_papers": [],
            "review_rounds": [],
            "metrics": {
                "turns": 0,
                "bash_calls": 0,
                "input_tokens": 0,
                "cached_tokens": 0,
                "cache_hit_rate_pct": 0.0,
                "output_tokens": 0,
                "elapsed_sec": 0.0,
                "cost_usd": 0.0,
                "model": "stub-deterministic" if use_stub else "",
            },
            "draft_id": None,
            "added_terms_count": 0,
            "error": None,
            "created_at": now,
            "started_at": now,
            "finished_at": None,
        }

        # Acquire global single-instance lock BEFORE spawning thread (raises ExtractionLockConflictError -> 409)
        self._acquire_global_lock(data_dir, job_doc)
        self._write_job_state(data_dir, job_doc)

        thread = threading.Thread(
            target=self._run_job_worker,
            name=f"extraction-job-{job_id}",
            daemon=True,
            kwargs={
                "job_id": job_id,
                "data_dir": data_dir.resolve(),
                "corpus_dir": corpus_dir.resolve(),
                "repo_root": repo_root.resolve(),
                "actor": actor,
                "mode": mode,
                "baseline_bundle": baseline_bundle,
                "domain_manifest": domain_manifest,
                "selected_source_ids": sel_sids,
                "selected_search_candidates": sel_cands,
                "allow_auto_search": bool(allow_auto_search),
                "use_stub": use_stub,
                "stub_delay_ms": effective_delay_ms,
            },
        )
        with self._mutex:
            self._worker_thread = thread
        thread.start()
        return job_doc

    def _mutate_active_job(
        self, data_dir: Path, job_id: str, mutator: Any, *, persist: bool = True
    ) -> dict[str, Any] | None:
        doc_to_write: dict[str, Any] | None = None
        with self._mutex:
            if self._active_job_id != job_id or self._active_snapshot is None:
                return None
            mutator(self._active_snapshot)
            doc_to_write = json.loads(json.dumps(self._active_snapshot))
            if self._lock_fd is not None:
                try:
                    lock_payload = {
                        "job_id": doc_to_write["job_id"],
                        "domain_id": doc_to_write["domain_id"],
                        "domain_name": doc_to_write["domain_name"],
                        "mode": doc_to_write["mode"],
                        "topic": doc_to_write["topic"],
                        "stage": doc_to_write["stage"],
                        "pid": os.getpid(),
                        "started_at": doc_to_write["started_at"],
                    }
                    os.ftruncate(self._lock_fd, 0)
                    os.lseek(self._lock_fd, 0, os.SEEK_SET)
                    os.write(
                        self._lock_fd,
                        (json.dumps(lock_payload, ensure_ascii=False) + "\n").encode("utf-8"),
                    )
                except OSError:
                    pass
        if persist and doc_to_write is not None:
            self._write_job_state(data_dir, doc_to_write)
        return doc_to_write

    def _is_cancelled(self, job_id: str) -> bool:
        with self._mutex:
            if self._active_job_id != job_id:
                return True
            return bool(self._cancel_event and self._cancel_event.is_set())

    def _run_job_worker(self, **kwargs: Any) -> None:
        run_extraction_job_worker(self, **kwargs)


extraction_job_manager = ExtractionJobManager()
