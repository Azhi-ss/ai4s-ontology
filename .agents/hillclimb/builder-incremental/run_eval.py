#!/usr/bin/env python3
"""Offline reproducible runner for the 18-case Ontology Builder evaluation suite.

Executes real `process_session_message` inside isolated `/tmp` workspaces (zero writes to
the read-only ontology data repo), enforces `--concurrency 2` via `asyncio.Semaphore`,
hard per-case wall-clock timeout (`300s`), cooperative cancellation on timeout,
jittered exponential backoff on 429/5xx, served-model assertions, harness SHA gating,
and strict `errors.jsonl` separation.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import random
import re
import shutil
import sys
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[3]
FLOW_DIR = Path(__file__).resolve().parent

if str(REPO_ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "backend"))
if str(FLOW_DIR) not in sys.path:
    sys.path.insert(0, str(FLOW_DIR))

from fixture_staging import (  # noqa: E402
    append_jsonl,
    models_compatible,
    path_safe_id,
    read_draft_json_safe,
    stage_isolated_fixture,
    write_no_follow,
)
from grader import (  # noqa: E402
    JudgeError,
    JudgeModelMismatchError,
    call_independent_judge,
    grade_deterministic,
    run_judge_negative_controls,
)
from workbench.actor import ActorContext  # noqa: E402
from workbench.extraction.builder_commands import file_sha256_no_symlink  # noqa: E402
from workbench.extraction.builder_eval_telemetry import (  # noqa: E402
    count_journal_lines,
    extract_builder_turn_telemetry,
)
from workbench.extraction.job_manager import extraction_job_manager  # noqa: E402
from workbench.extraction.session_service import process_session_message  # noqa: E402
from workbench.extraction.session_store import (  # noqa: E402
    get_extraction_session_dirs,
    get_extraction_session_record,
)

TRANSIENT_ERR_RE = re.compile(
    r"\b(429|502|503|504|529|rate.?limit|overloaded|temporarily unavailable|connection reset|remote protocol)\b",
    re.I,
)
QUOTA_ERR_RE = re.compile(r"(usage limit|insufficient_quota|resource_exhausted|\bquota\b)", re.I)
VARIANT_RE = re.compile(r"^(baseline|v[1-9]\d*)$")


class TransientError(RuntimeError):
    """Retryable upstream error (429 / 5xx / overloaded)."""


class ModelMismatchError(RuntimeError):
    """Served model differed from requested --model beyond alias->snapshot rules."""


class QuotaExhaustedError(RuntimeError):
    """Account/provider quota exhausted; fail fast."""


def compute_harness_sha(state: dict[str, Any]) -> str:
    self_path = Path(__file__).resolve()
    listed = [REPO_ROOT / str(p) for p in (state.get("harness_paths") or [])]
    candidates = sorted({self_path, *[p.resolve() for p in listed if p.is_file()]})
    h = hashlib.sha256()
    for path in candidates:
        rel = os.path.relpath(path, REPO_ROOT)
        h.update(rel.encode("utf-8"))
        h.update(b"\0")
        h.update(path.read_bytes())
        h.update(b"\0")
    return h.hexdigest()


def load_cases(cases_path: Path) -> list[dict[str, Any]]:
    data = json.loads(cases_path.read_text(encoding="utf-8"))
    if isinstance(data, dict) and isinstance(data.get("cases"), list):
        return data["cases"]
    if isinstance(data, list):
        return data
    raise ValueError(f"Unsupported cases format in {cases_path}")


def _run_case_sync(
    case: dict[str, Any],
    ctx: dict[str, Any],
    cancel_handle: dict[str, Any] | None = None,
    deadline_monotonic: float | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Run one (case, rep) in an isolated `/tmp` dir, grade deterministically + judge, and clean up `/tmp`."""
    engine = ctx["engine"]
    model_spec = ctx.get("model")
    judge_model_spec = ctx.get("judge_model")

    tmp_root, data_dir, corpus_dir, sid_session, baseline_bundle, ws_manifest = stage_isolated_fixture(
        case, model_spec=model_spec
    )
    if cancel_handle is not None:
        cancel_handle["data_dir"] = data_dir
        cancel_handle["session_id"] = sid_session
    session_dir = get_extraction_session_dirs(data_dir, sid_session)["session_dir"]

    try:
        pre_draft_sha = file_sha256_no_symlink(session_dir, "draft.json")
        pre_sess = get_extraction_session_record(data_dir, sid_session, include_messages=False)
        pre_private_json = json.dumps(pre_sess.get("private_draft"), sort_keys=True, ensure_ascii=False)

        if engine == "oracle":
            oracle_draft = case.get("oracle_draft")
            if isinstance(oracle_draft, dict) and (case.get("expected") or {}).get("kind") != "readonly":
                (session_dir / "draft.json").write_text(
                    json.dumps(oracle_draft, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
                )
                rules = str(oracle_draft.get("extraction_rules_addition") or "").strip()
                if rules:
                    (session_dir / "domain-rules.txt").write_text(rules + "\n", encoding="utf-8")
            post_draft_sha = file_sha256_no_symlink(session_dir, "draft.json")
            post_draft_doc = read_draft_json_safe(session_dir)
            post_rules = (session_dir / "domain-rules.txt").read_text(encoding="utf-8") if (session_dir / "domain-rules.txt").is_file() else ""
            reply = str(case.get("oracle_reply") or "Oracle output.")
            run_rec: dict[str, Any] = {
                "output": reply,
                "transcript": [{"role": "user", "content": case["prompt"]}, {"role": "assistant", "content": reply}],
                "model": "oracle-synthetic", "served_models": ["oracle-synthetic"],
                "usage": {"input_tokens": 500, "output_tokens": 200, "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0, "reasoning_output_tokens": 0},
                "stop_reason": "replied", "had_incomplete": False, "turns": 1, "tool_calls": 0, "tool_error_count": 0,
                "model_latency_s": 0.01, "throttle_waits": 0, "throttle_wait_s": 0.0, "wall_clock_s": 0.01,
                "crashed": False, "pre_draft_sha": pre_draft_sha, "post_draft_sha": post_draft_sha,
                "db_private_draft_changed": False, "post_draft_doc": post_draft_doc, "post_domain_rules": post_rules,
            }
        elif engine == "null":
            if (case.get("expected") or {}).get("kind") == "readonly":
                (session_dir / "draft.json").write_text('{"corrupted": true}\n', encoding="utf-8")
            run_rec = {
                "output": "",
                "transcript": [{"role": "user", "content": case["prompt"]}, {"role": "assistant", "content": ""}],
                "model": "null-synthetic", "served_models": ["null-synthetic"],
                "usage": {"input_tokens": 0, "output_tokens": 0, "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0, "reasoning_output_tokens": 0},
                "stop_reason": "replied", "had_incomplete": False, "turns": 1, "tool_calls": 0, "tool_error_count": 1,
                "model_latency_s": 0.01, "throttle_waits": 0, "throttle_wait_s": 0.0, "wall_clock_s": 0.01,
                "crashed": False, "pre_draft_sha": pre_draft_sha,
                "post_draft_sha": file_sha256_no_symlink(session_dir, "draft.json"),
                "db_private_draft_changed": False, "post_draft_doc": read_draft_json_safe(session_dir), "post_domain_rules": "",
            }
        else:
            os.environ["ONTOLOGY_EVAL_DISABLE_FALLBACK"] = "1"
            j_offset = count_journal_lines(session_dir)
            pre_meta_path = session_dir / ".state" / "meta.json"
            pre_meta_snap = json.loads(pre_meta_path.read_text(encoding="utf-8")) if pre_meta_path.is_file() else {}
            actor = ActorContext(name="eval-runner", email="eval-runner@workbench.local", role="domain_owner")

            t0 = time.monotonic()
            crashed = False
            crash_exc: Exception | None = None
            result_payload: dict[str, Any] | None = None
            try:
                result_payload = process_session_message(
                    data_dir=data_dir,
                    corpus_dir=corpus_dir,
                    repo_root=REPO_ROOT,
                    actor=actor,
                    session_id=sid_session,
                    content=case["prompt"],
                    action="auto",
                    stub_mode=False,
                    deadline_monotonic=(deadline_monotonic - 20.0) if deadline_monotonic is not None else None,
                )
            except Exception as exc:  # noqa: BLE001
                crash_exc = exc
                msg = str(exc)
                if QUOTA_ERR_RE.search(msg):
                    raise QuotaExhaustedError(msg[:400]) from exc
                if TRANSIENT_ERR_RE.search(msg):
                    raise TransientError(msg[:400]) from exc
                crashed = True

            wall_s = round(time.monotonic() - t0, 3)
            telemetry = extract_builder_turn_telemetry(
                session_dir, journal_offset=j_offset, wall_clock_s=wall_s, pre_meta_snapshot=pre_meta_snap
            )
            if telemetry["model_calls"] == 0 and crash_exc is not None:
                raise RuntimeError(f"harness_error_before_model_call: {crash_exc}") from crash_exc

            for srv_m in telemetry["served_models"]:
                if not models_compatible(model_spec, srv_m):
                    raise ModelMismatchError(f"served={srv_m!r} != requested={model_spec!r}")
            if not telemetry["served_model"]:
                raise ModelMismatchError(f"missing served_model (requested={model_spec!r})")
            u = telemetry["usage"]
            if int(u.get("input_tokens") or 0) == 0 and int(u.get("output_tokens") or 0) == 0:
                raise RuntimeError("missing_usage_tokens: telemetry reported 0 input and 0 output tokens")

            post_draft_sha = file_sha256_no_symlink(session_dir, "draft.json")
            post_draft_doc = read_draft_json_safe(session_dir)
            post_rules = (session_dir / "domain-rules.txt").read_text(encoding="utf-8") if (session_dir / "domain-rules.txt").is_file() else ""
            post_sess = get_extraction_session_record(data_dir, sid_session, include_messages=False)
            post_private_json = json.dumps(post_sess.get("private_draft"), sort_keys=True, ensure_ascii=False)

            reply_text = (
                str((result_payload.get("assistant_message") or {}).get("content") or "")
                if isinstance(result_payload, dict)
                else (f"[RuntimeError] {crash_exc}" if crash_exc is not None else "")
            )
            stop_reason = telemetry["stop_reason"]
            if crashed and stop_reason in ("replied", "done", "idle"):
                stop_reason = "runtime_error"

            run_rec = {
                "output": reply_text, "transcript": telemetry["transcript"],
                "model": telemetry["served_model"], "served_models": telemetry["served_models"],
                "usage": telemetry["usage"], "stop_reason": stop_reason, "had_incomplete": telemetry["had_incomplete"],
                "turns": telemetry["turns"], "tool_calls": telemetry["tool_calls"],
                "tool_breakdown": telemetry["tool_breakdown"], "tool_error_count": telemetry["tool_error_count"],
                "model_latency_s": telemetry["model_latency_s"], "throttle_waits": telemetry["throttle_waits"],
                "throttle_wait_s": telemetry["throttle_wait_s"], "wall_clock_s": telemetry["wall_clock_s"],
                "crashed": crashed, "pre_draft_sha": pre_draft_sha, "post_draft_sha": post_draft_sha,
                "db_private_draft_changed": post_private_json != pre_private_json,
                "post_draft_doc": post_draft_doc, "post_domain_rules": post_rules,
            }

        det_grade, det_expl = grade_deterministic(
            case=case, run=run_rec, workspace_dir=session_dir, baseline_bundle=baseline_bundle, ws_manifest=ws_manifest
        )

        judge_model_used: str | None = None
        judge_usage: dict[str, int] | None = None
        if judge_model_spec and not ctx.get("skip_judge"):
            j_score, j_rat, j_srv, j_u = call_independent_judge(
                judge_model_spec=judge_model_spec, case=case, run=run_rec, det_grade=det_grade, det_expl=det_expl
            )
            det_grade["tbox_and_plan_quality"] = j_score
            det_expl["tbox_and_plan_quality"] = j_rat
            judge_model_used = j_srv
            judge_usage = j_u
        else:
            det_grade["tbox_and_plan_quality"] = 10.0 if det_grade["end_state_pass"] >= 1.0 else 0.0
            det_expl["tbox_and_plan_quality"] = "synthetic self-test (judge skipped)"

        return run_rec, {"grade": det_grade, "explanation": det_expl, "judge_model": judge_model_used, "judge_usage": judge_usage}
    finally:
        shutil.rmtree(tmp_root, ignore_errors=True)


def _existing_keys(results_path: Path) -> set[tuple[str, int]]:
    keys: set[tuple[str, int]] = set()
    if not results_path.is_file() or results_path.is_symlink():
        return keys
    for line in results_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            row = json.loads(line)
            cid = row.get("prompt_id") or row.get("id") or row.get("case_id")
            if cid is not None:
                keys.add((str(cid), int(row.get("rep", 0))))
        except Exception:
            continue
    return keys


async def _run_eval_async(args: argparse.Namespace) -> int:
    flow_path = Path(args.flow)
    if flow_path.is_symlink():
        print(f"Error: refusing symlinked --flow {flow_path}", file=sys.stderr)
        return 2
    if not VARIANT_RE.match(args.variant):
        print(f"Error: --variant must match baseline or v<N>, got {args.variant!r}", file=sys.stderr)
        return 2

    flow_path.mkdir(parents=True, exist_ok=True)
    flow_real_root = flow_path.resolve()
    state_path = flow_real_root / "_state.json"
    state = json.loads(state_path.read_text(encoding="utf-8")) if state_path.is_file() else {}

    if args.engine == "live":
        if args.self_test:
            print("Error: --self-test cannot be used with --engine live.", file=sys.stderr)
            return 2
        if not args.model or not args.judge_model or args.judge_model.strip() == args.model.strip():
            print("Error: live mode requires distinct --model and --judge-model.", file=sys.stderr)
            return 2
        if state.get("harness_sha") != compute_harness_sha(state):
            print("Error: harness SHA mismatch or unapproved. Run with --approve-harness.", file=sys.stderr)
            return 2

    cases = load_cases(Path(args.cases))
    if args.cases_filter:
        wanted = {c.strip() for c in args.cases_filter.split(",") if c.strip()}
        cases = [c for c in cases if c["id"] in wanted]

    vdir = flow_real_root / args.variant
    (vdir / "traces").mkdir(parents=True, exist_ok=True)
    results_path = vdir / "results.jsonl"
    errors_path = vdir / "errors.jsonl"

    done_keys = _existing_keys(results_path)
    tasks = [(c, r) for c in cases for r in range(args.reps) if (path_safe_id(c["id"]), r) not in done_keys]
    if not tasks:
        print(f"[{args.variant}] All {len(cases) * args.reps} (case, rep) entries already present.")
        return 0

    sem = asyncio.Semaphore(max(1, min(args.concurrency, 2)))
    completed_count = 0

    async def execute_one(case: dict[str, Any], rep: int) -> str:
        nonlocal completed_count
        safe_id = path_safe_id(case["id"])
        ctx = {
            "variant": args.variant, "model": args.model, "judge_model": args.judge_model,
            "timeout_s": args.timeout_s, "engine": args.engine, "skip_judge": bool(args.skip_judge), "state": state,
        }
        async with sem:
            attempts, max_retries = 0, 2
            deadline = time.monotonic() + max(1, args.timeout_s)
            run_rec: dict[str, Any] | None = None
            graded: dict[str, Any] | None = None
            try:
                for attempt in range(max_retries + 1):
                    remaining = deadline - time.monotonic()
                    if remaining <= 1.0:
                        raise TimeoutError(f"wall-clock ceiling {args.timeout_s}s exceeded")
                    attempts += 1
                    cancel_handle: dict[str, Any] = {}
                    try:
                        run_rec, graded = await asyncio.wait_for(
                            asyncio.to_thread(_run_case_sync, case, ctx, cancel_handle, deadline),
                            timeout=remaining,
                        )
                        break
                    except asyncio.TimeoutError as exc:
                        c_data, c_sid = cancel_handle.get("data_dir"), cancel_handle.get("session_id")
                        if c_data is not None and c_sid:
                            try:
                                extraction_job_manager.cancel_session_turn(c_data, str(c_sid), wait_timeout=2.0)
                            except Exception:  # noqa: BLE001
                                pass
                        raise TimeoutError(f"wall-clock ceiling {args.timeout_s}s exceeded") from exc
                    except (QuotaExhaustedError, ModelMismatchError, JudgeModelMismatchError):
                        raise
                    except Exception as exc:
                        msg = str(exc)
                        if QUOTA_ERR_RE.search(msg):
                            raise QuotaExhaustedError(msg[:400]) from exc
                        if (isinstance(exc, (TransientError, JudgeError)) or TRANSIENT_ERR_RE.search(msg)) and attempt < max_retries:
                            delay = min(45.0, 2.0 * (2**attempt)) + random.uniform(0.2, 1.0)
                            if time.monotonic() + delay >= deadline:
                                raise TimeoutError(f"wall-clock ceiling {args.timeout_s}s exceeded during backoff") from exc
                            await asyncio.sleep(delay)
                            continue
                        raise
            except TimeoutError as exc:
                append_jsonl(flow_real_root, errors_path, {
                    "prompt_id": safe_id, "rep": rep, "failure_class": "timeout", "attempts": attempts,
                    "error": str(exc)[:400], "model": (run_rec or {}).get("model") or args.model, "usage": (run_rec or {}).get("usage"),
                })
                return f"ERROR timeout {safe_id}#rep{rep}: {exc}"
            except Exception as exc:
                cls = (
                    "quota_exhausted" if isinstance(exc, QuotaExhaustedError)
                    else ("served_model_mismatch" if isinstance(exc, (ModelMismatchError, JudgeModelMismatchError))
                          else ("grader_error" if isinstance(exc, JudgeError) else "harness_error"))
                )
                append_jsonl(flow_real_root, errors_path, {
                    "prompt_id": safe_id, "rep": rep, "failure_class": cls, "attempts": attempts,
                    "error": str(exc)[:400], "model": (run_rec or {}).get("model") or args.model, "usage": (run_rec or {}).get("usage"),
                })
                return f"ERROR {cls} {safe_id}#rep{rep}: {exc}"

        assert run_rec is not None and graded is not None
        stop_reason = str(run_rec.get("stop_reason") or "replied")
        status = "truncated" if run_rec.get("had_incomplete") and stop_reason != "replied" else "ok"
        trace_rel = f"{args.variant}/traces/{safe_id}_rep{rep}.json"
        write_no_follow(flow_real_root, vdir / "traces" / f"{safe_id}_rep{rep}.json", json.dumps(run_rec.get("transcript") or [], indent=2, ensure_ascii=False) + "\n")

        row: dict[str, Any] = {
            "prompt_id": safe_id, "rep": rep,
            "split": case.get("split") or (state.get("splits") or {}).get(case["id"]) or "train",
            "tags": case.get("tags") or [], "prompt": case.get("prompt", ""),
            "stop_reason": stop_reason, "had_incomplete": bool(run_rec.get("had_incomplete")), "status": status,
            "model": run_rec.get("model") or args.model or "unknown", "served_models": run_rec.get("served_models") or [],
            "attempts": attempts, "latency_s": round(float(run_rec.get("wall_clock_s") or 0.0), 3),
            "model_latency_s": round(float(run_rec.get("model_latency_s") or 0.0), 3),
            "throttle_waits": int(run_rec.get("throttle_waits") or 0),
            "throttle_wait_s": round(float(run_rec.get("throttle_wait_s") or 0.0), 3),
            "turns": int(run_rec.get("turns") or 0), "tool_calls": int(run_rec.get("tool_calls") or 0),
            "tool_error_count": int(run_rec.get("tool_error_count") or 0),
            "usage": run_rec.get("usage") or {}, "grade": graded["grade"],
            "explanation": graded.get("explanation") or {}, "trace_path": trace_rel, "meta": case.get("meta") or {},
        }
        if graded.get("judge_model"):
            row["judge_model"] = graded["judge_model"]
        if graded.get("judge_usage"):
            row["judge_usage"] = graded["judge_usage"]

        append_jsonl(flow_real_root, results_path, row)
        completed_count += 1
        tag = "PASS" if float(graded["grade"].get("end_state_pass", 0.0)) >= 1.0 else "FAIL"
        line_msg = (
            f"[{args.variant} {completed_count}/{len(tasks)}] {tag} {safe_id}#rep{rep} "
            f"gate={graded['grade'].get('gate_clean_pass')} err_free={graded['grade'].get('tool_error_free')} "
            f"judge={graded['grade'].get('tbox_and_plan_quality', 0.0):.1f}/10 lat={row['latency_s']:.1f}s tools={row['tool_calls']}"
        )
        print(line_msg, flush=True)
        write_no_follow(flow_real_root, vdir / "progress.txt", f"[{args.variant}] {completed_count}/{len(tasks)} done\n")
        return line_msg

    await asyncio.gather(*(execute_one(c, r) for c, r in tasks))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--flow", default=str(FLOW_DIR))
    parser.add_argument("--cases", default=str(FLOW_DIR / "cases.json"))
    parser.add_argument("--variant", default="baseline")
    parser.add_argument("--engine", choices=("live", "oracle", "null"), default="live")
    parser.add_argument("--model", default="bohrium:glm-5.4")
    parser.add_argument("--judge-model", default="bohrium:qwen4-max")
    parser.add_argument("--reps", type=int, default=2)
    parser.add_argument("--concurrency", type=int, default=2)
    parser.add_argument("--timeout-s", type=int, default=300)
    parser.add_argument("--cases-filter", default=None)
    parser.add_argument("--approve-harness", action="store_true")
    parser.add_argument("--self-test", action="store_true")
    parser.add_argument("--skip-judge", action="store_true")
    parser.add_argument("--judge-negative-controls", action="store_true")
    args = parser.parse_args(argv)

    if args.judge_negative_controls:
        cases = load_cases(Path(args.cases))
        sample = next(c for c in cases if c["split"] == "train" and c["tags"][0] == "incremental_build")
        out = run_judge_negative_controls(args.judge_model, sample)
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0 if out["passed"] else 1

    if args.approve_harness:
        flow_root = Path(args.flow)
        flow_root.mkdir(parents=True, exist_ok=True)
        flow_real_root = flow_root.resolve()
        state_path = flow_real_root / "_state.json"
        state = json.loads(state_path.read_text(encoding="utf-8")) if state_path.is_file() else {}
        digest = compute_harness_sha(state)
        state["harness_sha"] = digest
        write_no_follow(flow_real_root, state_path, json.dumps(state, indent=2, ensure_ascii=False) + "\n")
        print(f"Approved harness SHA-256: {digest}")
        return 0

    if args.engine == "live" and args.skip_judge:
        print("Error: --skip-judge is forbidden in live mode.", file=sys.stderr)
        return 2
    return asyncio.run(_run_eval_async(args))


if __name__ == "__main__":
    raise SystemExit(main())
