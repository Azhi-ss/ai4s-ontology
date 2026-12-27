#!/usr/bin/env python3
"""Container-side episode executor calling real production workbench factories inside ephemeral OrbStack Docker."""

from __future__ import annotations

import inspect
import json
import os
import queue
import re
import shutil
import sys
import threading
import time
import types
from pathlib import Path
from typing import Any


def _install_fastapi_shim() -> None:
    if "fastapi" in sys.modules:
        return
    fa = types.ModuleType("fastapi")

    class _HTTPException(Exception):
        def __init__(self, status_code: int = 500, detail: str = "") -> None:
            super().__init__(detail)
            self.status_code = status_code
            self.detail = detail

    fa.Depends = lambda x=None: x  # type: ignore[attr-defined]
    fa.Header = lambda default=None, **kw: default  # type: ignore[attr-defined]
    fa.HTTPException = _HTTPException  # type: ignore[attr-defined]
    fa.Request = object  # type: ignore[attr-defined]
    sys.modules["fastapi"] = fa


_FORBIDDEN_CMD_RE = re.compile(
    r"(/runner_ro|/flow_ro|/verifier_ro|\.agents/hillclimb|snapshot_input\.json|episode_result\.json|\.\./\.\.)",
    re.I,
)


def _make_container_bash_wrapper(session_dir: Path, extra_env: dict[str, str]):
    """Keep bash anchored in ephemeral container session_dir and block any access to runner/eval harness paths."""
    sess_str = str(session_dir.resolve())

    def _wrap(argv: list[str], cwd: str, env: dict[str, str]) -> tuple[list[str], str, dict[str, str]]:
        merged = dict(env or {})
        merged.update(extra_env)
        merged["HOME"] = sess_str
        merged["TMPDIR"] = str((session_dir / ".tmp").resolve())
        merged["FREEHAND_SESSION"] = sess_str
        merged["PYTHONPATH"] = "/repo_ro/backend"
        for k in ("HARNESS_API_KEY", "OPENAI_API_KEY", "ONTOLOGY_LLM_API_KEY"):
            merged.pop(k, None)
        joined_cmd = " ".join(str(a) for a in (argv or []))
        if _FORBIDDEN_CMD_RE.search(joined_cmd):
            deny_argv = [
                "/bin/sh",
                "-c",
                "echo 'SANDBOX_DENIED: access to harness runner or paths outside session workspace is forbidden' >&2; exit 126",
            ]
            return deny_argv, sess_str, merged
        return argv, sess_str, merged

    return _wrap


def _build_runtime_llm(model: str, api_base: str, api_key: str) -> Any:
    from workbench.qa_engine.llm_config import RuntimeLlmConfig

    return RuntimeLlmConfig(
        online=bool(api_base and api_key),
        mode="online" if (api_base and api_key) else "offline",
        source="harness_evolve_container",
        provider_id="bohrium",
        model=model or "offline-smoke",
        base_url=api_base or "",
        api_key=api_key or "",
        context_window=128000,
    )


def _extract_compact_transcript(sess_dir: Path, goal: str, final_reply: str) -> list[dict[str, Any]]:
    """Build compact per-turn transcript from FreeHand journal.jsonl for train trace diagnosis."""
    jpath = sess_dir / "log" / "journal.jsonl"
    if not jpath.is_file():
        return [{"role": "user", "content": goal}, {"role": "assistant", "content": final_reply}]

    events: list[dict[str, Any]] = []
    for raw in jpath.read_text(encoding="utf-8", errors="replace").splitlines():
        if not raw.strip():
            continue
        try:
            ev = json.loads(raw)
        except Exception:
            continue
        kind = str(ev.get("type") or ev.get("kind") or "")
        if kind in ("model_call", "call", "response", "turn", "tool", "tool_result", "note", "compaction"):
            rec: dict[str, Any] = {"event": kind}
            for k in ("turn", "name", "tool", "status", "ok", "rc", "exit_code", "usage", "tokens_before", "estimated_tokens_after"):
                if k in ev:
                    rec[k] = ev[k]
            for tk in ("command", "args", "output", "result", "text", "error", "message"):
                if tk in ev and ev[tk] is not None:
                    val = ev[tk]
                    sval = val if isinstance(val, str) else json.dumps(val, ensure_ascii=False)
                    rec[tk] = sval[:800] + (f"...[+{len(sval)-800}c]" if len(sval) > 800 else "")
            events.append(rec)
    return [
        {"role": "user", "content": goal},
        {"role": "system", "journal_events": events[-60:]},
        {"role": "assistant", "content": final_reply},
    ]


def _run_builder_episode(snap: dict[str, Any], ws_ro: Path, work_dir: Path, runtime_llm: Any, timeout_s: int) -> dict[str, Any]:
    from workbench.extraction.builder_commands import (
        build_builder_workspace_context,
        expand_builder_command,
        file_sha256_no_symlink,
    )
    from workbench.extraction.builder_guard_and_heal import (
        ReadonlyDraftLock,
        run_single_deterministic_self_heal_if_needed,
        should_enforce_readonly_draft_guard,
    )
    from workbench.extraction.job_prompts_and_stub import (
        SANDBOX_CLI_SRC,
        _prepare_freehand_extraction_agent,
        build_extraction_request_extra,
    )
    from workbench.extraction.review_bridge import ExtractionLoopbackBridge
    from workbench.meta_schema.models import LiteratureAlignmentManifest, OntologyBundle

    sess_dir = work_dir / "session"
    sess_dir.mkdir(parents=True, exist_ok=True)
    (sess_dir / ".tmp").mkdir(parents=True, exist_ok=True)
    shutil.copytree(ws_ro, sess_dir, dirs_exist_ok=True)
    shutil.copyfile(SANDBOX_CLI_SRC, sess_dir / "extraction_cli.py")

    base_bundle = OntologyBundle.model_validate_json((sess_dir / "baseline" / "ontology.json").read_text(encoding="utf-8"))
    manifest = LiteratureAlignmentManifest.model_validate_json((sess_dir / "literature-manifest.json").read_text(encoding="utf-8"))
    target_mod = str(snap.get("target_module_id") or "")
    did = str(snap.get("domain_id") or base_bundle.domain_id)
    dname = str(snap.get("domain_name") or base_bundle.domain_name)
    bver = str(snap.get("baseline_version") or base_bundle.version)
    mode = str(snap.get("mode") or "incremental")
    tk = str(snap.get("task_kind") or "")
    budget = snap.get("budget") or {}
    max_turns = min(25, max(8, int(budget.get("max_tool_calls") or 8) * 2))

    hist_msgs: list[dict[str, Any]] = []
    hist_file = sess_dir / "conversation_history.json"
    if hist_file.is_file():
        hist_msgs = json.loads(hist_file.read_text(encoding="utf-8"))

    effective_cmd = "build" if tk == "builder_build" else ("refine" if tk == "builder_refine" else None)
    pre_draft_sha = file_sha256_no_symlink(sess_dir, "draft.json")
    readonly_guarded = should_enforce_readonly_draft_guard(
        session={"messages": hist_msgs},
        session_dir=sess_dir,
        effective_cmd=effective_cmd,  # type: ignore[arg-type]
        user_text=str(snap.get("goal") or ""),
        pre_draft_sha=pre_draft_sha,
    )

    audit_dir = work_dir / "audit"
    trace_dir = work_dir / "trace"
    audit_dir.mkdir(parents=True, exist_ok=True)
    trace_dir.mkdir(parents=True, exist_ok=True)
    request_extra = build_extraction_request_extra(runtime_llm.model)

    bridge = ExtractionLoopbackBridge(
        workspace_dir=sess_dir,
        vault_dir=sess_dir,
        audit_dir=audit_dir,
        baseline_bundle=base_bundle,
        topic_prompt=str(snap.get("goal") or ""),
        runtime_llm=runtime_llm,
        request_extra=request_extra,
        domain_manifest=manifest,
        allow_auto_search=False,
        stub_mode=not runtime_llm.online,
        target_module_id=target_mod,
    )
    port = bridge.start()
    t0 = time.monotonic()
    deadline = t0 + max(20, timeout_s)
    tool_errors = 0
    tool_calls_count = 0
    tool_log: list[dict[str, Any]] = []

    try:
        agent = _prepare_freehand_extraction_agent(
            repo_root=Path("/repo_ro"),
            session_dir=sess_dir,
            trace_dir=trace_dir,
            data_dir=work_dir / "data_unused",
            baseline_bundle=base_bundle,
            allowed_scopes=[{"domain_id": did, "version": bver}],
            corpus_dir=work_dir / "corpus_unused",
            bridge_port=port,
            bridge_token=bridge.token,
            runtime_llm=runtime_llm,
            request_extra=request_extra,
            max_turns=max_turns,
            bash_timeout_s=30,
            draft_readonly=readonly_guarded,
            host_vault_dir=sess_dir,
            domain_manifest=manifest,
            topic_prompt=str(snap.get("goal") or ""),
            target_module_id=target_mod,
        )
        agent.bash_argv_wrapper = _make_container_bash_wrapper(
            sess_dir,
            {
                "EXTRACTION_BRIDGE_URL": f"http://127.0.0.1:{port}",
                "EXTRACTION_BRIDGE_TOKEN": bridge.token,
                "EXTRACTION_DRAFT_READONLY": "1" if readonly_guarded else "0",
            },
        )

        def _obs(kind: str, data: dict[str, Any]) -> None:
            nonlocal tool_errors, tool_calls_count
            if time.monotonic() >= deadline:
                try:
                    agent.cancel()
                except Exception:
                    pass
            if kind == "tool_start":
                tool_calls_count += 1
            elif kind == "tool_end":
                res_s = str(data.get("result") or "")
                is_err = ("exit_code:" in res_s and "exit_code: 0" not in res_s) or res_s.startswith("ERROR:")
                if is_err:
                    tool_errors += 1
                tool_log.append(
                    {
                        "name": str(data.get("name") or "bash"),
                        "args_preview": json.dumps(data.get("args") or {}, ensure_ascii=False)[:240],
                        "result_chars": len(res_s),
                        "is_error": is_err,
                        "result_head": res_s[:260],
                    }
                )

        agent.observer = _obs

        ctx_kwargs: dict[str, Any] = {
            "mode": mode,
            "domain_id": did,
            "domain_name": dname,
            "baseline_version": bver,
            "target_module_id": target_mod,
        }
        ctx_params = inspect.signature(build_builder_workspace_context).parameters
        if "session_dir" in ctx_params:
            ctx_kwargs["session_dir"] = sess_dir
        if "draft_readonly" in ctx_params:
            ctx_kwargs["draft_readonly"] = readonly_guarded
        ctx_block = build_builder_workspace_context(**ctx_kwargs)
        hist_block = ""
        if hist_msgs:
            hist_lines = [f"[{m.get('role')}] {m.get('content')}" for m in hist_msgs if isinstance(m, dict)]
            hist_block = "\n<prior_conversation>\n" + "\n".join(hist_lines) + "\n</prior_conversation>\n"

        turn_body = (
            expand_builder_command(effective_cmd, str(snap.get("goal") or ""))
            if effective_cmd is not None
            else str(snap.get("goal") or "")
        )
        full_prompt = f"{ctx_block}{hist_block}\n\n{turn_body}"

        with ReadonlyDraftLock(sess_dir, active=readonly_guarded):
            status, reply = agent.submit(full_prompt, clear_cancel=False)

        status, reply, did_heal = run_single_deterministic_self_heal_if_needed(
            agent=agent,
            session_dir=sess_dir,
            host_vault_dir=sess_dir,
            baseline_bundle=base_bundle,
            domain_manifest=manifest,
            topic_summary=str(snap.get("goal") or "")[:80],
            target_module_id=target_mod,
            synced_draft_sha=None,
            readonly_guarded=readonly_guarded,
            fh_status=status,
            final_reply=reply,
            is_cancelled=lambda: False,
            set_stage=lambda _k, _t=None: None,
            max_heal_turns=6,
            deadline_monotonic=deadline,
        )

        artifacts: list[str] = []
        for fn in ("draft.json", "domain-rules.txt"):
            sp = sess_dir / fn
            if sp.is_file():
                shutil.copyfile(sp, work_dir / fn)
                artifacts.append(fn)

        transcript = _extract_compact_transcript(sess_dir, str(snap.get("goal") or ""), reply)
        transcript.append({"role": "system", "tool_log": tool_log, "did_heal": did_heal, "readonly_guarded": readonly_guarded})

        return {
            "output": reply,
            "transcript": transcript,
            "model": runtime_llm.model,
            "usage": {
                "input_tokens": int(agent.meta.get("input_tokens") or 0),
                "output_tokens": int(agent.meta.get("output_tokens") or 0),
            },
            "stop_reason": "end_turn" if status in ("replied", "done") else str(status),
            "tool_calls": tool_calls_count,
            "tool_errors": tool_errors,
            "latency_s": round(time.monotonic() - t0, 3),
            "artifacts": artifacts,
        }
    finally:
        bridge.stop()


def _run_qa_episode(snap: dict[str, Any], ws_ro: Path, work_dir: Path, runtime_llm: Any, timeout_s: int) -> dict[str, Any]:
    from workbench.qa_engine.freehand_adapter import prepare_freehand_agent
    from workbench.qa_engine.qa_contract_guard import (
        compose_initial_submit_text,
        run_agent_with_contract_heal,
    )

    did = str(snap.get("domain_id") or "")
    dname = str(snap.get("domain_name") or did)
    ver = str(snap.get("version") or "0.3.0")
    mid = str(snap.get("module_id") or "")

    data_dir = work_dir / "data"
    dom_dir = data_dir / "domains" / did
    parsed_dir = dom_dir / "parsed"
    parsed_dir.mkdir(parents=True, exist_ok=True)
    mf_obj = json.loads((ws_ro / "literature-manifest.json").read_text(encoding="utf-8"))
    for ent in mf_obj.get("entries") or []:
        if ent.get("inclusion_status") == "included" and ent.get("parsed_rel_path"):
            src_md = ws_ro / ent["parsed_rel_path"]
            if src_md.is_file():
                dst_md = parsed_dir / src_md.name
                shutil.copyfile(src_md, dst_md)
                ent["parsed_rel_path"] = f"domains/{did}/parsed/{src_md.name}"
    (dom_dir / "literature-manifest.json").write_text(json.dumps(mf_obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    # Stage release ontology bundle if present
    base_ont = ws_ro / "baseline" / "ontology.json"
    if base_ont.is_file():
        rel_dir = dom_dir / "releases" / ver
        rel_dir.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(base_ont, rel_dir / "ontology.json")

    sess_dir = work_dir / "session"
    sess_dir.mkdir(parents=True, exist_ok=True)
    (sess_dir / ".tmp").mkdir(parents=True, exist_ok=True)
    shutil.copytree(ws_ro, sess_dir, dirs_exist_ok=True)

    scopes = [{"domain_id": did, "display_name": dname, "version": ver, "module_id": mid}]
    persisted_scopes = [{"domain_id": did, "version": ver, "module_id": mid}]
    t0 = time.monotonic()
    deadline = t0 + max(20, timeout_s)

    agent = prepare_freehand_agent(
        data_dir=data_dir,
        repo_root=Path("/repo_ro"),
        session_dir=sess_dir,
        runtime_llm=runtime_llm,
        allowed_scopes=scopes,
        corpus_dir=None,
        max_turns=12,
        harness_variant="v2",
        deadline_monotonic=deadline,
        web_search_enabled=False,
        bridge=None,
        is_offline=not runtime_llm.online,
    )
    # Restore workspace CATALOG.md (which includes cross-module status table) if present
    if (ws_ro / "CATALOG.md").is_file():
        shutil.copyfile(ws_ro / "CATALOG.md", sess_dir / "CATALOG.md")

    agent.bash_argv_wrapper = _make_container_bash_wrapper(sess_dir, {"ONTOLOGY_DATA_DIR": str(data_dir)})

    tool_calls_count = 0
    tool_errors = 0
    tool_log: list[dict[str, Any]] = []

    def _obs(kind: str, data: dict[str, Any]) -> None:
        nonlocal tool_calls_count, tool_errors
        if time.monotonic() >= deadline:
            try:
                agent.cancel()
            except Exception:
                pass
        if kind == "tool_start":
            tool_calls_count += 1
        elif kind == "tool_end":
            res_s = str(data.get("result") or "")
            is_err = ("exit_code:" in res_s and "exit_code: 0" not in res_s) or res_s.startswith(("ERROR:", "ACCESS_DENIED:"))
            if is_err:
                tool_errors += 1
            tool_log.append(
                {
                    "name": str(data.get("name") or "bash"),
                    "args_preview": json.dumps(data.get("args") or {}, ensure_ascii=False)[:240],
                    "result_chars": len(res_s),
                    "is_error": is_err,
                    "result_head": res_s[:260],
                }
            )

    agent.observer = _obs
    sub_kwargs: dict[str, Any] = {
        "variant": "v2",
        "effective_scopes": scopes,
        "web_search_enabled": False,
        "user_text": str(snap.get("goal") or ""),
    }
    if "session_dir" in inspect.signature(compose_initial_submit_text).parameters:
        sub_kwargs["session_dir"] = sess_dir
    submit_text = compose_initial_submit_text(**sub_kwargs)
    st, reply, did_heal, heal_issues = run_agent_with_contract_heal(
        agent=agent,
        submit_text=submit_text,
        variant="v2",
        is_offline=not runtime_llm.online,
        cancel_ev=threading.Event(),
        emitted_chunks=[],
        ev_queue=queue.Queue(),
        data_dir=data_dir,
        session_dir=sess_dir,
        persisted_scopes=persisted_scopes,
        corpus_dir=None,
        web_search_enabled=False,
        bridge=None,
        primary_mod=mid,
        default_max_turns=12,
        deadline_monotonic=deadline,
    )

    cites: list[dict[str, Any]] = []
    cpath = sess_dir / "citations.json"
    artifacts: list[str] = []
    if cpath.is_file():
        shutil.copyfile(cpath, work_dir / "citations.json")
        artifacts.append("citations.json")
        try:
            cites = json.loads(cpath.read_text(encoding="utf-8"))
        except Exception:
            cites = []

    transcript = _extract_compact_transcript(sess_dir, str(snap.get("goal") or ""), reply)
    transcript.append({"role": "system", "tool_log": tool_log, "did_heal": did_heal, "heal_issues": heal_issues})

    return {
        "output": {"answer": reply, "citations": cites},
        "transcript": transcript,
        "model": runtime_llm.model,
        "usage": {
            "input_tokens": int(agent.meta.get("input_tokens") or 0),
            "output_tokens": int(agent.meta.get("output_tokens") or 0),
        },
        "stop_reason": "end_turn" if st in ("replied", "done") else str(st),
        "tool_calls": tool_calls_count,
        "tool_errors": tool_errors,
        "latency_s": round(time.monotonic() - t0, 3),
        "artifacts": artifacts,
    }


def main() -> int:
    _install_fastapi_shim()
    work_dir = Path("/tmp/work")
    ws_ro = Path("/workspace_ro")
    snap_in_path = work_dir / "snapshot_input.json"
    snap = json.loads(snap_in_path.read_text(encoding="utf-8"))
    try:
        snap_in_path.unlink(missing_ok=True)
    except OSError:
        pass

    model = os.environ.get("HARNESS_MODEL", "")
    api_base = os.environ.get("HARNESS_API_BASE", "")
    api_key_env = os.environ.get("HARNESS_API_KEY_ENV", "HARNESS_API_KEY")
    api_key = os.environ.get(api_key_env, "")
    timeout_s = int(os.environ.get("HARNESS_TIMEOUT_S", "120"))

    runtime_llm = _build_runtime_llm(model, api_base, api_key)
    tk = str(snap.get("task_kind") or "")
    if tk.startswith("qa_"):
        result = _run_qa_episode(snap, ws_ro, work_dir, runtime_llm, timeout_s)
    else:
        result = _run_builder_episode(snap, ws_ro, work_dir, runtime_llm, timeout_s)

    (work_dir / "episode_result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
