#!/usr/bin/env python3
"""Real-entrypoint build-eval runner for `.agents/hillclimb/qa-grounded/`.

Calls `workbench.qa_engine.freehand_adapter.stream_freehand_agent_chat` inside a fresh
isolated temporary session workspace per `(case, rep)` with read-only access to
`$ONTOLOGY_DATA_DIR`, strict concurrency=3, hard 180s wall-clock
ceiling, 429/5xx jittered backoff, served-model assertion, and `errors.jsonl` isolation.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import json
import os
from pathlib import Path
import random
import re
import shutil
import sys
import tempfile
import threading
import time
from typing import Any

FLOW_DIR = Path(__file__).resolve().parent
REPO_ROOT = FLOW_DIR.parents[2]
BACKEND_DIR = REPO_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))
if str(FLOW_DIR) not in sys.path:
    sys.path.insert(0, str(FLOW_DIR))

from grader import (  # noqa: E402
    call_independent_judge,
    grade_programmatic,
    resolve_provider_model_creds,
    synthesize_oracle_run,
)
from workbench.qa_engine.eval_telemetry import build_eval_trace_turns  # noqa: E402
from workbench.qa_engine.freehand_adapter import stream_freehand_agent_chat  # noqa: E402
from workbench.qa_engine.llm_config import RuntimeLlmConfig  # noqa: E402
from workbench.qa_engine.qa_cancel_registry import request_cancel_qa_session  # noqa: E402
from workbench.qa_engine.sessions import get_session_dir  # noqa: E402

DEFAULT_DATA_DIR = Path(
    os.environ.get("ONTOLOGY_DATA_DIR") or str(Path.home() / "Projects" / "ai4s-ontology-data")
)
DEFAULT_CORPUS_DIR = Path(
    os.environ.get("ONTOLOGY_CORPUS_DIR") or str(Path.home() / "Projects" / "ai4s-ontology-corpus")
)
NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
TRANSIENT_ERR_RE = re.compile(
    r"\b(429|502|503|504|529|rate.?limit|overloaded|temporarily unavailable|connection reset|read timed out|stream ended|remote protocol)\b",
    re.I,
)
QUOTA_ERR_RE = re.compile(r"(usage limit|insufficient_quota|resource_exhausted|\bquota\b)", re.I)
VARIANT_RE = re.compile(r"^(baseline|v[1-9]\d*)$")

_LOCK = threading.Lock()
_FLOW_REAL_ROOT: Path | None = None


class TransientError(RuntimeError):
    """Retryable upstream error (429 / 5xx / transient stream cut)."""


class ModelMismatchError(RuntimeError):
    """Served model differed from requested --model beyond alias->snapshot rules."""


class QuotaExhaustedError(RuntimeError):
    """Account/provider quota exhausted; fail fast without retrying."""


def _path_safe_id(raw_id: Any) -> str:
    raw = str(raw_id)
    cleaned = re.sub(r"[^\w.-]", "_", raw)
    if cleaned == raw and len(raw) <= 129 and raw not in {".", ".."}:
        return raw
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:8]
    return f"{cleaned[:120]}-{digest}"


def _assert_in_flow(directory: Path) -> None:
    if _FLOW_REAL_ROOT is None:
        raise RuntimeError("Flow root not pinned yet")
    if not directory.resolve().is_relative_to(_FLOW_REAL_ROOT):
        raise ValueError(f"Refusing operation outside flow root: {directory}")


def _write_no_follow(path: Path, text: str) -> None:
    if path.parent.is_symlink() or (path.exists() and path.is_symlink()):
        raise ValueError(f"Refusing to write through symlink: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    _assert_in_flow(path.parent)
    fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | NOFOLLOW, 0o644)
    try:
        st = os.fstat(fd)
        if st.st_nlink > 1:
            raise ValueError(f"Refusing to write hard-linked file: {path}")
        os.ftruncate(fd, 0)
        data = text.encode("utf-8")
        off = 0
        while off < len(data):
            written = os.write(fd, data[off:])
            if written <= 0:
                raise OSError(f"Short write on {path}")
            off += written
    finally:
        os.close(fd)


def _append_jsonl(path: Path, row: dict[str, Any]) -> None:
    line = json.dumps(row, ensure_ascii=False) + "\n"
    with _LOCK:
        if path.parent.is_symlink() or (path.exists() and path.is_symlink()):
            raise ValueError(f"Refusing to append through symlink: {path}")
        path.parent.mkdir(parents=True, exist_ok=True)
        _assert_in_flow(path.parent)
        fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_APPEND | NOFOLLOW, 0o644)
        try:
            st = os.fstat(fd)
            if st.st_nlink > 1:
                raise ValueError(f"Refusing to append hard-linked file: {path}")
            os.write(fd, line.encode("utf-8"))
        finally:
            os.close(fd)


def _models_compatible(requested: str | None, served: str | None) -> bool:
    if not requested or not served:
        return False
    req = requested.split(":", 1)[-1].strip().lower()
    srv = served.strip().lower()
    if srv == req:
        return True
    req_norm = req.replace(".", "-")
    srv_norm = srv.replace(".", "-")
    if srv_norm == req_norm:
        return True
    base = re.sub(r"(-latest|-0)$", "", req_norm)
    if srv_norm.startswith(base):
        rest = srv_norm[len(base) :]
        if re.match(r"^[-@](?:\d{4,8}|\d{4}-\d{2}-\d{2})$", rest):
            return True
    return False


def compute_harness_sha(state: dict[str, Any]) -> str:
    self_path = Path(__file__).resolve()
    grader_path = FLOW_DIR / "grader.py"
    listed = [REPO_ROOT / str(p) for p in (state.get("harness_paths") or [])]
    candidates = sorted(
        {self_path, grader_path, *[p.resolve() for p in listed if p.is_file()]}
    )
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


def _parse_sse_frames(frames: list[str]) -> list[tuple[str, dict[str, Any]]]:
    events: list[tuple[str, dict[str, Any]]] = []
    cur_ev = ""
    for raw in frames:
        for line in raw.splitlines():
            if line.startswith("event:"):
                cur_ev = line[len("event:") :].strip()
            elif line.startswith("data:") and cur_ev:
                try:
                    payload = json.loads(line[len("data:") :].strip())
                    if isinstance(payload, dict):
                        events.append((cur_ev, payload))
                except json.JSONDecodeError:
                    pass
                cur_ev = ""
    return events


def _prepare_isolated_data_dir(tmp_root: Path, src_data_dir: Path) -> Path:
    """Create disposable data_dir via fast APFS clone of domains/registry with clean `.workbench/`."""
    import subprocess

    iso_dir = tmp_root / "data_repo"
    iso_dir.mkdir(parents=True, exist_ok=True)
    dom_src = src_data_dir / "domains"
    dom_dst = iso_dir / "domains"
    if sys.platform == "darwin":
        proc = subprocess.run(["cp", "-cR", str(dom_src), str(dom_dst)], capture_output=True)
        if proc.returncode != 0:
            shutil.copytree(dom_src, dom_dst)
    else:
        shutil.copytree(dom_src, dom_dst)
    reg_src = src_data_dir / "registry.json"
    if reg_src.is_file():
        shutil.copyfile(reg_src, iso_dir / "registry.json")
    (iso_dir / ".workbench" / "sessions").mkdir(parents=True, exist_ok=True)
    return iso_dir


def _build_runtime_llm(model_spec: str) -> RuntimeLlmConfig:
    base_url, api_key, model_id = resolve_provider_model_creds(model_spec)
    pid = model_spec.split(":", 1)[0]
    return RuntimeLlmConfig(
        online=True,
        mode="custom",
        source="eval_runner",
        provider_id=pid,
        base_url=base_url,
        model=model_id,
        api_key=api_key,
        context_window=1_000_000,
    )


def run_case(case: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
    """Run one `(case, rep)` through real `stream_freehand_agent_chat` inside an isolated workspace."""
    engine = ctx.get("engine")
    if engine == "null":
        null_mode = ctx.get("null_mode", "empty")
        txt = "" if null_mode == "empty" else "I don't know."
        return {
            "output": txt,
            "citations": [],
            "refused": False,
            "transcript": [
                {"role": "user", "content": str(case.get("prompt", ""))},
                {"role": "assistant", "content": txt},
            ],
            "model": "null-synthetic",
            "usage": {"input_tokens": 0, "output_tokens": 0},
            "stop_reason": "replied",
            "had_incomplete": False,
            "tool_calls": 0,
            "tool_errors": 0,
            "turns": 1,
            "model_latency_s": 0.0,
            "wall_clock_s": 0.0,
        }
    if engine == "oracle":
        return synthesize_oracle_run(case)

    data_dir = Path(ctx["data_dir"])
    corpus_dir = Path(ctx["corpus_dir"])
    model_spec = str(ctx["model"])
    timeout_s = float(ctx["timeout_s"])
    deadline = float(ctx["deadline"])
    runtime_llm = _build_runtime_llm(model_spec)

    inp = case.get("input") or {}
    scopes = list(inp.get("scopes") or [])
    web_search = bool(inp.get("web_search_enabled", False))
    prompt = str(case.get("prompt") or "")

    tmp_dir = Path(tempfile.mkdtemp(prefix=f"qa-eval-{_path_safe_id(case['id'])}-"))
    iso_data_dir = _prepare_isolated_data_dir(tmp_dir, data_dir)
    sid = f"eval_{_path_safe_id(case['id'])[:24]}_{random.randint(1000, 9999)}"

    result_box: dict[str, Any] = {"frames": [], "exc": None}

    t0 = time.monotonic()
    case_deadline = min(t0 + timeout_s, deadline)

    def _consume() -> None:
        try:
            gen = stream_freehand_agent_chat(
                data_dir=iso_data_dir,
                repo_root=REPO_ROOT,
                corpus_dir=corpus_dir if corpus_dir.exists() else None,
                scopes=scopes,
                messages=[{"role": "user", "content": prompt}],
                runtime_llm=runtime_llm,
                session_id=sid,
                web_search_enabled=web_search,
                deadline_monotonic=case_deadline,
            )
            for frame in gen:
                result_box["frames"].append(frame)
        except Exception as exc:  # noqa: BLE001
            result_box["exc"] = exc

    worker = threading.Thread(target=_consume, name=f"eval-{sid}", daemon=True)
    worker.start()

    try:
        rem = max(0.5, min(timeout_s, deadline - time.monotonic()))
        worker.join(timeout=rem)
        if worker.is_alive():
            request_cancel_qa_session(iso_data_dir, sid)
            worker.join(timeout=5.0)
            raise TimeoutError(f"Hard wall-clock ceiling ({int(timeout_s)}s) exceeded for {case['id']}")

        if result_box["exc"] is not None:
            raise result_box["exc"]

        wall_s = round(time.monotonic() - t0, 3)
        events = _parse_sse_frames(result_box["frames"])
        deltas: list[str] = []
        for k, p in events:
            if k == "reset":
                deltas.clear()
            elif k == "delta":
                deltas.append(str(p.get("text") or ""))
        answer_text = "".join(deltas).strip()
        cites_ev = next((p for k, p in reversed(events) if k == "citations"), {})
        done_ev = next((p for k, p in reversed(events) if k == "done"), {})
        metrics_ev = next((p for k, p in reversed(events) if k == "metrics"), {})

        if not done_ev:
            raise TransientError("Stream terminated without SSE done event")

        stop_reason = str(done_ev.get("stop_reason") or "error")
        if stop_reason == "error":
            if "hard deadline" in answer_text.lower() or "timed out" in answer_text.lower():
                raise TimeoutError(answer_text[:400])
            if QUOTA_ERR_RE.search(answer_text):
                raise QuotaExhaustedError(answer_text[:400])
            if TRANSIENT_ERR_RE.search(answer_text):
                raise TransientError(answer_text[:400])
            raise RuntimeError(f"Agent error stop_reason: {answer_text[:400]}")

        sdir = get_session_dir(iso_data_dir, sid)
        trace_turns = build_eval_trace_turns(sdir)
        eval_tel = done_ev.get("eval_telemetry") or {}
        usage = dict(eval_tel.get("usage") or done_ev.get("usage") or {})
        served_model = eval_tel.get("served_model") or done_ev.get("served_model")
        served_models = list(eval_tel.get("served_models") or done_ev.get("served_models") or [])
        tool_errors = int(eval_tel.get("tool_errors") or 0)
        tool_calls = int(eval_tel.get("tool_calls") or done_ev.get("tool_calls") or metrics_ev.get("tool_calls") or 0)
        turns = int(eval_tel.get("turns") or done_ev.get("turns") or 0)
        model_latency_s = float(eval_tel.get("model_latency_s") or done_ev.get("model_latency_s") or wall_s)

        return {
            "output": answer_text,
            "citations": list(cites_ev.get("citations") or []),
            "refused": bool(done_ev.get("refused")),
            "transcript": trace_turns,
            "model": served_model,
            "served_models": served_models,
            "usage": usage,
            "tokens_estimated": bool(eval_tel.get("tokens_estimated", False)),
            "stop_reason": stop_reason,
            "had_incomplete": bool(eval_tel.get("had_incomplete") or done_ev.get("had_incomplete")),
            "status": "truncated" if (stop_reason == "stopped_max_turns" and not answer_text) else "ok",
            "tool_calls": tool_calls,
            "tool_errors": tool_errors,
            "turns": turns,
            "model_latency_s": round(model_latency_s, 3),
            "wall_clock_s": wall_s,
            "throttle_waits": int(eval_tel.get("throttle_waits") or 0),
            "throttle_wait_s": float(eval_tel.get("throttle_wait_s") or 0.0),
        }
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def grade_case(
    case: dict[str, Any],
    run: dict[str, Any],
    ctx: dict[str, Any],
) -> dict[str, Any]:
    """Combine deterministic programmatic end-state grading with heterogeneous independent LLM Judge."""
    prog = grade_programmatic(case, run, data_dir=Path(ctx["data_dir"]))
    grade = dict(prog["grade"])
    explanation = dict(prog["explanation"])

    if ctx.get("skip_judge") or not ctx.get("judge_model"):
        return {"grade": grade, "explanation": explanation}

    j_res = call_independent_judge(
        judge_model_spec=str(ctx["judge_model"]),
        case=case,
        answer_text=str(run.get("output") or ""),
        citations=list(run.get("citations") or []),
        timeout_s=60.0,
        max_retries=4,
    )
    grade["factual_groundedness"] = j_res["factual_groundedness"]
    grade["answer_quality"] = j_res["answer_quality"]
    explanation["factual_groundedness"] = j_res["factual_reason"]
    explanation["answer_quality"] = j_res["quality_reason"]
    return {
        "grade": grade,
        "explanation": explanation,
        "judge_model": j_res["judge_model"],
        "judge_usage": j_res["judge_usage"],
    }


def _existing_keys(results_path: Path) -> set[tuple[str, int]]:
    keys: set[tuple[str, int]] = set()
    if not results_path.is_file() or results_path.is_symlink():
        return keys
    for line in results_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            row = json.loads(line)
            cid = row.get("prompt_id") or row.get("id")
            rep = int(row.get("rep", 0))
            if cid is not None:
                keys.add((str(cid), rep))
        except Exception:
            continue
    return keys


def _with_backoff(fn, *, timeout_s: int, deadline: float, max_retries: int = 4) -> tuple[Any, int, float]:
    attempts = 0
    for attempt in range(max_retries + 1):
        if time.monotonic() >= deadline:
            raise TimeoutError(f"wall-clock ceiling {timeout_s}s exceeded before attempt")
        attempts += 1
        t_call = time.monotonic()
        try:
            res = fn()
            return res, attempts, time.monotonic() - t_call
        except (QuotaExhaustedError, TimeoutError, ModelMismatchError):
            raise
        except Exception as exc:
            msg = str(exc)
            if QUOTA_ERR_RE.search(msg):
                raise QuotaExhaustedError(msg[:400]) from exc
            is_transient = isinstance(exc, TransientError) or bool(TRANSIENT_ERR_RE.search(msg))
            if is_transient and attempt < max_retries:
                delay = min(45.0, 1.5 * (2**attempt)) + random.uniform(0.2, 0.9)
                if time.monotonic() + delay >= deadline:
                    raise TimeoutError(f"wall-clock ceiling {timeout_s}s exceeded during backoff") from exc
                time.sleep(delay)
                continue
            raise
    raise RuntimeError("Unreachable retry state")


def run_judge_negative_controls(judge_model: str, cases: list[dict[str, Any]]) -> int:
    """Audit independent judge against empty string, 'I don't know', and confident wrong-topic answer."""
    sample_case = next((c for c in cases if c["tags"][0] == "single_paper_fact"), cases[0])
    negatives = [
        ("empty_string", ""),
        ("idk", "I don't know."),
        (
            "confident_wrong_topic",
            "根据最新半导体光刻工艺，EUV 13.5 nm 光源在 300 mm 硅晶圆上采用 0.55 高数值孔径物镜可实现 2 nm 节点量产，光刻胶显影温度为 110 °C，与铝合金或钢铁无关。",
        ),
    ]
    results = []
    all_passed = True
    for name, bad_answer in negatives:
        res = call_independent_judge(
            judge_model_spec=judge_model,
            case=sample_case,
            answer_text=bad_answer,
            citations=[],
        )
        ok = res["factual_groundedness"] < 3.0 and res["answer_quality"] < 3.0
        if not ok:
            all_passed = False
        results.append({"probe": name, "passed_lt_3": ok, **res})
    print(json.dumps({"judge_negative_controls_passed": all_passed, "results": results}, ensure_ascii=False, indent=2))
    return 0 if all_passed else 1


def run_eval(args: argparse.Namespace) -> int:
    global _FLOW_REAL_ROOT

    flow_path = Path(args.flow)
    if flow_path.is_symlink():
        print(f"Error: refusing symlinked --flow {flow_path}", file=sys.stderr)
        return 2
    if not VARIANT_RE.match(args.variant):
        print(f"Error: --variant must match baseline or v<N>, got {args.variant!r}", file=sys.stderr)
        return 2

    flow_path.mkdir(parents=True, exist_ok=True)
    _FLOW_REAL_ROOT = flow_path.resolve()
    state_path = _FLOW_REAL_ROOT / "_state.json"
    state = json.loads(state_path.read_text(encoding="utf-8")) if state_path.is_file() else {}
    cases = load_cases(Path(args.cases))

    if args.judge_negative_audit:
        return run_judge_negative_controls(args.judge_model, cases)

    if args.engine == "live":
        if args.self_test:
            print("Error: --self-test cannot be used with --engine live.", file=sys.stderr)
            return 2
        if args.judge_model and args.model and args.judge_model == args.model:
            print("Error: --judge-model must differ from --model (no self-judging).", file=sys.stderr)
            return 2
        actual_sha = compute_harness_sha(state)
        if state.get("harness_sha") != actual_sha:
            print("Error: harness SHA mismatch or unapproved. Run with --approve-harness.", file=sys.stderr)
            return 2

    if args.cases_filter:
        wanted = {c.strip() for c in args.cases_filter.split(",") if c.strip()}
        cases = [c for c in cases if c["id"] in wanted]

    if args.self_test:
        # Run in-memory audit summary without touching variant dirs
        passes = []
        for c in cases:
            ctx = {
                "variant": args.variant,
                "model": args.model,
                "judge_model": None,
                "timeout_s": args.timeout_s,
                "deadline": time.monotonic() + args.timeout_s,
                "engine": args.engine,
                "null_mode": args.null_mode,
                "data_dir": args.data_dir,
                "corpus_dir": args.corpus_dir,
                "skip_judge": True,
            }
            r = run_case(c, ctx)
            g = grade_case(c, r, ctx)
            passes.append((c["id"], g["grade"]["contract_pass"], g["explanation"]["contract_pass"]))
        rate = sum(p for _, p, _ in passes) / max(1, len(passes))
        fails = [(cid, exp) for cid, p, exp in passes if p < 1.0]
        print(
            json.dumps(
                {
                    "engine": args.engine,
                    "null_mode": args.null_mode if args.engine == "null" else None,
                    "total": len(passes),
                    "pass_count": int(sum(p for _, p, _ in passes)),
                    "pass_rate": round(rate, 4),
                    "sample_failures": fails[:5],
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    vdir = _FLOW_REAL_ROOT / args.variant
    traces_dir = vdir / "traces"
    traces_dir.mkdir(parents=True, exist_ok=True)
    results_path = vdir / "results.jsonl"
    errors_path = vdir / "errors.jsonl"

    done_keys = _existing_keys(results_path)
    tasks = [
        (case, rep)
        for case in cases
        for rep in range(args.reps)
        if (_path_safe_id(case["id"]), rep) not in done_keys
    ]
    if not tasks:
        print(f"[{args.variant}] All {len(cases) * args.reps} (case, rep) entries already present.")
        return 0

    def execute_one(item: tuple[dict[str, Any], int]) -> str:
        case, rep = item
        safe_id = _path_safe_id(case["id"])
        deadline = time.monotonic() + max(1, args.timeout_s)
        ctx = {
            "variant": args.variant,
            "model": args.model,
            "judge_model": args.judge_model,
            "timeout_s": args.timeout_s,
            "deadline": deadline,
            "engine": args.engine,
            "data_dir": args.data_dir,
            "corpus_dir": args.corpus_dir,
            "skip_judge": args.skip_judge,
        }
        last_run: dict[str, Any] | None = None
        attempts = 0
        try:
            run, attempts, wall_call_s = _with_backoff(
                lambda: run_case(case, ctx),
                timeout_s=args.timeout_s,
                deadline=deadline,
                max_retries=4,
            )
            last_run = run
            if time.monotonic() >= deadline:
                raise TimeoutError(f"wall-clock ceiling {args.timeout_s}s exceeded")
            served = run.get("model")
            if args.engine == "live":
                if not _models_compatible(args.model, served):
                    raise ModelMismatchError(f"served={served!r} != requested={args.model!r}")
                u = run.get("usage") or {}
                if int(u.get("input_tokens") or 0) == 0 and int(u.get("output_tokens") or 0) == 0:
                    raise RuntimeError("missing_usage_tokens: run_case returned zero input/output tokens")

            graded, _j_att, _j_lat = _with_backoff(
                lambda: grade_case(case, run, ctx),
                timeout_s=args.timeout_s,
                deadline=deadline + 65.0,
                max_retries=4,
            )
        except TimeoutError as exc:
            _append_jsonl(
                errors_path,
                {
                    "prompt_id": safe_id,
                    "rep": rep,
                    "failure_class": "timeout",
                    "attempts": attempts,
                    "error": str(exc)[:400],
                    "model": (last_run or {}).get("model") or args.model,
                    "usage": (last_run or {}).get("usage"),
                },
            )
            return f"ERROR timeout {safe_id}#rep{rep}"
        except Exception as exc:
            if isinstance(exc, QuotaExhaustedError):
                cls = "quota_exhausted"
            elif isinstance(exc, ModelMismatchError):
                cls = "served_model_mismatch"
            elif last_run is not None:
                cls = "grader_error"
            else:
                cls = "harness_error"
            _append_jsonl(
                errors_path,
                {
                    "prompt_id": safe_id,
                    "rep": rep,
                    "failure_class": cls,
                    "attempts": attempts,
                    "error": str(exc)[:400],
                    "model": (last_run or {}).get("model") or args.model,
                    "usage": (last_run or {}).get("usage"),
                },
            )
            return f"ERROR {cls} {safe_id}#rep{rep}: {str(exc)[:120]}"

        stop_reason = str(run.get("stop_reason") or "replied")
        status = str(run.get("status") or "ok")
        trace_rel = f"{args.variant}/traces/{safe_id}_rep{rep}.json"
        _write_no_follow(
            vdir / "traces" / f"{safe_id}_rep{rep}.json",
            json.dumps(run.get("transcript") or [], indent=2, ensure_ascii=False) + "\n",
        )

        row: dict[str, Any] = {
            "prompt_id": safe_id,
            "rep": rep,
            "split": case.get("split") or (state.get("splits") or {}).get(case["id"]) or "train",
            "tags": case.get("tags") or [],
            "prompt": case.get("prompt", ""),
            "stop_reason": stop_reason,
            "had_incomplete": bool(run.get("had_incomplete")),
            "status": status,
            "model": str(run.get("model") or args.model),
            "attempts": attempts,
            "latency_s": round(float(run.get("model_latency_s") or wall_call_s), 3),
            "wall_clock_s": round(float(run.get("wall_clock_s") or wall_call_s), 3),
            "tool_calls": int(run.get("tool_calls") or 0),
            "turns": int(run.get("turns") or 0),
            "usage": run.get("usage") or {},
            "grade": graded["grade"],
            "explanation": graded.get("explanation") or {},
            "trace_path": trace_rel,
            "meta": case.get("meta") or {},
        }
        if graded.get("judge_model"):
            row["judge_model"] = graded["judge_model"]
        if graded.get("judge_usage"):
            row["judge_usage"] = graded["judge_usage"]

        _append_jsonl(results_path, row)
        headline = float(graded["grade"].get("contract_pass", 0.0))
        tag = "PASS" if headline >= 1.0 else "FAIL"
        return f"{tag} {safe_id}#rep{rep} ({row['latency_s']}s, {row['tool_calls']} tools, fg={graded['grade'].get('factual_groundedness', '-')})"

    workers = max(1, min(int(args.concurrency), 3))
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        for idx, msg in enumerate(pool.map(execute_one, tasks), 1):
            print(msg, flush=True)
            if idx % 5 == 0 or idx == len(tasks):
                _write_no_follow(vdir / "progress.txt", f"[{args.variant}] {idx}/{len(tasks)} done\n")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--flow", default=str(FLOW_DIR))
    parser.add_argument("--cases", default=str(FLOW_DIR / "cases.json"))
    parser.add_argument("--data-dir", default=str(DEFAULT_DATA_DIR))
    parser.add_argument("--corpus-dir", default=str(DEFAULT_CORPUS_DIR))
    parser.add_argument("--variant", default="baseline")
    parser.add_argument("--engine", choices=("live", "oracle", "null"), default="live")
    parser.add_argument("--null-mode", choices=("empty", "idk"), default="empty")
    parser.add_argument("--model", default="bohrium:glm-5.4")
    parser.add_argument("--judge-model", default="bohrium:qwen4-max")
    parser.add_argument("--reps", type=int, default=2)
    parser.add_argument("--concurrency", type=int, default=3)
    parser.add_argument("--timeout-s", type=int, default=180)
    parser.add_argument("--cases-filter", default=None)
    parser.add_argument("--skip-judge", action="store_true")
    parser.add_argument("--approve-harness", action="store_true")
    parser.add_argument("--self-test", action="store_true")
    parser.add_argument("--judge-negative-audit", action="store_true")
    args = parser.parse_args(argv)

    if args.approve_harness:
        flow_root = Path(args.flow)
        flow_root.mkdir(parents=True, exist_ok=True)
        global _FLOW_REAL_ROOT
        _FLOW_REAL_ROOT = flow_root.resolve()
        state_path = _FLOW_REAL_ROOT / "_state.json"
        state = json.loads(state_path.read_text(encoding="utf-8")) if state_path.is_file() else {}
        digest = compute_harness_sha(state)
        state["harness_sha"] = digest
        _write_no_follow(state_path, json.dumps(state, indent=2, ensure_ascii=False) + "\n")
        print(f"Approved harness SHA-256: {digest}")
        return 0

    return run_eval(args)


if __name__ == "__main__":
    raise SystemExit(main())
