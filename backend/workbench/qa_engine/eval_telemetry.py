"""Read-only evaluation telemetry & SCHEMA.md Turn[] trace extractor for FreeHand QA turns."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from workbench.qa_engine.freehand_runtime import agent as fh_agent
from workbench.qa_engine.llm_config import RuntimeLlmConfig
from workbench.qa_engine.offline_bash import approx_tokens, compute_turn_metrics

_DEFAULT_MAX_TOOL_CHARS = 24_000


def resolve_pricing_per_token(runtime_llm: RuntimeLlmConfig) -> dict[str, float] | None:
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


def snapshot_journal_line_count(session_dir: Path) -> int:
    """Return current line count of `session_dir/log/journal.jsonl` before starting a turn."""
    jpath = session_dir / "log" / "journal.jsonl"
    if not jpath.is_file():
        return 0
    try:
        with jpath.open("rb") as fh:
            return sum(1 for _ in fh)
    except OSError:
        return 0


def _read_journal_events(session_dir: Path, start_line: int = 0) -> list[dict[str, Any]]:
    jpath = session_dir / "log" / "journal.jsonl"
    if not jpath.is_file():
        return []
    events: list[dict[str, Any]] = []
    try:
        with jpath.open("r", encoding="utf-8", errors="replace") as fh:
            for idx, line in enumerate(fh):
                if idx < start_line:
                    continue
                stripped = line.strip()
                if not stripped:
                    continue
                try:
                    obj = json.loads(stripped)
                except json.JSONDecodeError:
                    continue
                if isinstance(obj, dict):
                    events.append(obj)
    except OSError:
        return []
    return events


def extract_turn_journal_telemetry(
    session_dir: Path,
    *,
    start_line: int = 0,
) -> dict[str, Any]:
    """Extract served model IDs, truncation/incomplete flags, and call counts from `journal.jsonl`."""
    events = _read_journal_events(session_dir, start_line=start_line)
    served_models: list[str] = []
    had_incomplete = False
    model_calls = 0
    tool_calls = 0
    tool_errors = 0
    journal_latency_s = 0.0
    j_in = 0
    j_out = 0
    j_cache_read = 0
    j_cache_write = 0
    j_reasoning = 0

    for ev in events:
        kind = ev.get("kind")
        if kind == "model_call":
            model_calls += 1
            raw_m = ev.get("model")
            if isinstance(raw_m, str) and raw_m.strip():
                clean_m = raw_m.strip()
                if clean_m not in served_models:
                    served_models.append(clean_m)
            status = str(ev.get("status") or "").strip().lower()
            inc = ev.get("incomplete")
            if status == "incomplete" or (
                isinstance(inc, dict) and str(inc.get("reason") or "").lower() == "length"
            ):
                had_incomplete = True
            j_in += int(ev.get("input_tokens") or 0)
            j_out += int(ev.get("output_tokens") or 0)
            j_cache_read += int(ev.get("cached_tokens") or 0)
            j_cache_write += int(ev.get("cache_write_tokens") or 0)
            j_reasoning += int(ev.get("reasoning_tokens") or 0)
            journal_latency_s += float(ev.get("latency_s") or 0.0)
        elif kind == "tool_call":
            tool_calls += 1
        elif kind == "tool_result":
            rc = ev.get("exit_code")
            if (rc is not None and int(rc) != 0) or bool(ev.get("killed")):
                tool_errors += 1
        elif kind == "tool_error":
            tool_errors += 1

    served_model = served_models[-1] if served_models else None
    return {
        "served_models": served_models,
        "served_model": served_model,
        "had_incomplete": had_incomplete,
        "journal_model_calls": model_calls,
        "journal_tool_calls": tool_calls,
        "journal_tool_errors": tool_errors,
        "journal_latency_s": round(journal_latency_s, 3),
        "journal_usage": {
            "input_tokens": j_in,
            "output_tokens": j_out,
            "cache_read_input_tokens": j_cache_read,
            "cache_creation_input_tokens": j_cache_write,
            "reasoning_output_tokens": j_reasoning,
        },
    }


def build_turn_metrics_and_telemetry(
    *,
    session_dir: Path,
    before_meta: dict[str, Any],
    after_meta: dict[str, Any],
    journal_start_line: int,
    fh_status: str,
    wall_clock_s: float,
    runtime_llm: RuntimeLlmConfig,
    submit_text: str,
    answer_text: str,
    tool_steps: list[dict[str, Any]],
    is_offline: bool,
    citation_verify_ms: float,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Compute UI-compatible metrics AND lossless raw eval telemetry without overwriting API usage."""
    j_info = extract_turn_journal_telemetry(session_dir, start_line=journal_start_line)

    raw_in = max(0, int(after_meta.get("input_tokens", 0)) - int(before_meta.get("input_tokens", 0)))
    raw_out = max(0, int(after_meta.get("output_tokens", 0)) - int(before_meta.get("output_tokens", 0)))
    raw_cache_read = max(
        0, int(after_meta.get("cached_tokens", 0)) - int(before_meta.get("cached_tokens", 0))
    )
    raw_cache_write = max(
        0,
        int(after_meta.get("cache_write_tokens", 0)) - int(before_meta.get("cache_write_tokens", 0)),
    )
    raw_reasoning = max(
        0,
        int(after_meta.get("reasoning_tokens", 0)) - int(before_meta.get("reasoning_tokens", 0)),
    )

    if raw_in == 0 and raw_out == 0 and j_info["journal_model_calls"] > 0:
        ju = j_info["journal_usage"]
        raw_in = int(ju["input_tokens"])
        raw_out = int(ju["output_tokens"])
        raw_cache_read = int(ju["cache_read_input_tokens"])
        raw_cache_write = int(ju["cache_creation_input_tokens"])
        raw_reasoning = int(ju["reasoning_output_tokens"])

    raw_usage = {
        "input_tokens": raw_in,
        "output_tokens": raw_out,
        "cache_read_input_tokens": raw_cache_read,
        "cache_creation_input_tokens": raw_cache_write,
        "reasoning_output_tokens": raw_reasoning,
    }
    tokens_estimated = bool(raw_in == 0 and raw_out == 0)

    display_tokens_in = raw_in if raw_in > 0 else approx_tokens(submit_text)
    display_tokens_out = raw_out if raw_out > 0 else approx_tokens(answer_text)
    context_tokens = int(after_meta.get("last_context_tokens") or 0)
    if context_tokens == 0:
        context_tokens = display_tokens_in + display_tokens_out

    bash_calls = max(0, int(after_meta.get("bash_calls", 0)) - int(before_meta.get("bash_calls", 0)))
    graph_calls = max(
        0, int(after_meta.get("graph_calls", 0)) - int(before_meta.get("graph_calls", 0))
    )
    meta_tool_calls = max(
        0, int(after_meta.get("tool_calls", 0)) - int(before_meta.get("tool_calls", 0))
    )
    model_calls = max(
        0, int(after_meta.get("model_calls", 0)) - int(before_meta.get("model_calls", 0))
    )
    turns_delta = max(0, int(after_meta.get("turn", 0)) - int(before_meta.get("turn", 0)))
    turn_num = int(after_meta.get("turn") or 0)

    model_latency_s = round(
        max(
            0.0,
            float(after_meta.get("model_latency_s", 0.0))
            - float(before_meta.get("model_latency_s", 0.0)),
        ),
        3,
    )
    if model_latency_s == 0.0 and j_info["journal_latency_s"] > 0.0:
        model_latency_s = float(j_info["journal_latency_s"])
    throttle_waits = max(
        0, int(after_meta.get("throttle_waits", 0)) - int(before_meta.get("throttle_waits", 0))
    )
    throttle_wait_s = round(
        max(
            0.0,
            float(after_meta.get("throttle_wait_s", 0.0))
            - float(before_meta.get("throttle_wait_s", 0.0)),
        ),
        3,
    )
    clean_wall_s = round(max(0.0, float(wall_clock_s)), 3)

    cost_known = bool(after_meta.get("cost_known", True))
    cost_delta: float | None = (
        round(
            max(
                0.0,
                float(after_meta.get("cost_usd", 0.0)) - float(before_meta.get("cost_usd", 0.0)),
            ),
            6,
        )
        if cost_known and not is_offline
        else None
    )

    step_bash_count = sum(1 for s in tool_steps if s.get("tool") == "bash")
    step_non_bash_count = sum(1 for s in tool_steps if s.get("tool") != "bash")
    effective_bash = bash_calls or step_bash_count
    effective_graph = graph_calls or step_non_bash_count
    effective_tool_calls = meta_tool_calls or len(tool_steps) or (effective_bash + effective_graph)

    metrics = compute_turn_metrics(
        tokens_in=display_tokens_in,
        tokens_out=display_tokens_out,
        context_tokens=context_tokens,
        runtime_llm=runtime_llm,
        elapsed_sec=clean_wall_s,
        bash_calls=effective_bash,
        graph_calls=effective_graph,
        cached_tokens=raw_cache_read,
        reasoning_tokens=raw_reasoning,
        turn=turn_num,
        model_calls=model_calls,
        cost_usd=cost_delta,
    )
    metrics["citation_verify_ms"] = citation_verify_ms
    metrics["tool_calls"] = effective_tool_calls
    metrics["cache_write_tokens"] = raw_cache_write
    metrics["usage"] = raw_usage
    metrics["tokens_estimated"] = tokens_estimated
    metrics["served_models"] = j_info["served_models"]
    metrics["served_model"] = j_info["served_model"]
    metrics["model_latency_s"] = model_latency_s
    metrics["throttle_waits"] = throttle_waits
    metrics["throttle_wait_s"] = throttle_wait_s
    metrics["wall_clock_s"] = clean_wall_s
    metrics["turns"] = turns_delta
    metrics["stop_reason"] = str(fh_status or "error")
    metrics["had_incomplete"] = bool(j_info["had_incomplete"])

    eval_telemetry = {
        "served_models": j_info["served_models"],
        "served_model": j_info["served_model"],
        "usage": raw_usage,
        "tokens_estimated": tokens_estimated,
        "model_latency_s": model_latency_s,
        "throttle_waits": throttle_waits,
        "throttle_wait_s": throttle_wait_s,
        "wall_clock_s": clean_wall_s,
        "turns": turns_delta,
        "model_calls": model_calls or j_info["journal_model_calls"],
        "tool_calls": effective_tool_calls,
        "tool_errors": j_info["journal_tool_errors"],
        "stop_reason": str(fh_status or "error"),
        "had_incomplete": bool(j_info["had_incomplete"]),
    }
    return metrics, eval_telemetry


def _pretty_json_str(raw: Any) -> str:
    if isinstance(raw, str):
        stripped = raw.strip()
        if not stripped:
            return "{}"
        try:
            parsed = json.loads(stripped)
            return json.dumps(parsed, ensure_ascii=False, indent=2)
        except json.JSONDecodeError:
            return stripped
    return json.dumps(raw, ensure_ascii=False, indent=2)


def _read_tool_output_file(
    session_dir: Path,
    raw_output_path: Any,
    max_chars: int = _DEFAULT_MAX_TOOL_CHARS,
) -> str | None:
    if not isinstance(raw_output_path, str) or not raw_output_path.strip():
        return None
    cand = Path(raw_output_path)
    if not cand.is_file():
        cand = session_dir / "log" / "outputs" / cand.name
    if not cand.is_file():
        return None
    try:
        text = cand.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    if len(text) > max_chars:
        return text[:max_chars] + f"\n...[truncated {len(text) - max_chars} chars]"
    return text


def _turns_from_transcript_json(
    session_dir: Path,
    *,
    include_system: bool = True,
    max_tool_result_chars: int = _DEFAULT_MAX_TOOL_CHARS,
) -> list[dict[str, Any]]:
    tpath = session_dir / "transcript.json"
    if not tpath.is_file():
        return []
    try:
        raw = json.loads(tpath.read_text(encoding="utf-8", errors="replace"))
    except (OSError, json.JSONDecodeError):
        return []
    items = raw.get("items") if isinstance(raw, dict) else None
    if not isinstance(items, list):
        return []

    turns: list[dict[str, Any]] = []
    if include_system:
        prompt_p = session_dir / "prompt.md"
        if prompt_p.is_file():
            sys_txt = prompt_p.read_text(encoding="utf-8", errors="replace").strip()
            if sys_txt:
                turns.append({"role": "system", "content": sys_txt})

    call_name_by_id: dict[str, str] = {}
    for item in items:
        if not isinstance(item, dict):
            continue
        role = str(item.get("role") or "")
        if role == "user":
            content = item.get("content")
            if isinstance(content, list):
                text_parts = [
                    str(p.get("text") or "")
                    for p in content
                    if isinstance(p, dict) and p.get("text")
                ]
                content_str = "\n".join(text_parts)
            else:
                content_str = str(content or "")
            turns.append({"role": "user", "content": content_str})
        elif role == "assistant":
            thinking = str(item.get("reasoning_content") or item.get("reasoning") or "").strip()
            text = str(item.get("content") or "")
            tool_calls = item.get("tool_calls") or []
            attached_thinking = False
            if isinstance(tool_calls, list) and tool_calls:
                for tc in tool_calls:
                    if not isinstance(tc, dict):
                        continue
                    fn = tc.get("function") if isinstance(tc.get("function"), dict) else {}
                    tname = str(fn.get("name") or tc.get("name") or "bash")
                    tc_id = str(tc.get("id") or "")
                    if tc_id:
                        call_name_by_id[tc_id] = tname
                    entry: dict[str, Any] = {
                        "role": "tool_call",
                        "name": tname,
                        "content": _pretty_json_str(fn.get("arguments") or tc.get("arguments") or "{}"),
                    }
                    if thinking and not attached_thinking:
                        entry["thinking"] = thinking
                        attached_thinking = True
                    turns.append(entry)
            if text.strip() or not tool_calls:
                entry = {"role": "assistant", "content": text}
                if thinking and not attached_thinking:
                    entry["thinking"] = thinking
                turns.append(entry)
        elif role == "tool":
            tc_id = str(item.get("tool_call_id") or "")
            tname = call_name_by_id.get(tc_id)
            out_txt = str(item.get("content") or "")
            if len(out_txt) > max_tool_result_chars:
                out_txt = (
                    out_txt[:max_tool_result_chars]
                    + f"\n...[truncated {len(out_txt) - max_tool_result_chars} chars]"
                )
            entry = {"role": "tool_result", "content": out_txt}
            if tname:
                entry["name"] = tname
            turns.append(entry)
    return turns


def build_eval_trace_turns(
    session_dir: Path,
    *,
    start_line: int = 0,
    include_system: bool = True,
    max_tool_result_chars: int = _DEFAULT_MAX_TOOL_CHARS,
) -> list[dict[str, Any]]:
    """Convert `journal.jsonl` (or fallback `transcript.json`) into `SCHEMA.md` `Turn[]`."""
    events = _read_journal_events(session_dir, start_line=start_line)
    if not events:
        return _turns_from_transcript_json(
            session_dir,
            include_system=include_system,
            max_tool_result_chars=max_tool_result_chars,
        )

    turns: list[dict[str, Any]] = []
    if include_system:
        prompt_p = session_dir / "prompt.md"
        if prompt_p.is_file():
            sys_txt = prompt_p.read_text(encoding="utf-8", errors="replace").strip()
            if sys_txt:
                turns.append({"role": "system", "content": sys_txt})

    pending_thinking: list[str] = []
    for ev in events:
        kind = ev.get("kind")
        if kind == "user":
            turns.append({"role": "user", "content": str(ev.get("text") or "")})
        elif kind == "reasoning":
            rtxt = str(ev.get("text") or "").strip()
            if rtxt:
                pending_thinking.append(rtxt)
        elif kind == "tool_call":
            tname = str(ev.get("tool") or "bash")
            entry: dict[str, Any] = {
                "role": "tool_call",
                "name": tname,
                "content": _pretty_json_str(ev.get("args")),
            }
            if pending_thinking:
                entry["thinking"] = "\n\n".join(pending_thinking)
                pending_thinking.clear()
            turns.append(entry)
        elif kind == "tool_result":
            tname = str(ev.get("tool") or "bash")
            file_txt = _read_tool_output_file(
                session_dir, ev.get("output"), max_chars=max_tool_result_chars
            )
            rc = ev.get("exit_code")
            dur = ev.get("duration_s")
            killed = bool(ev.get("killed"))
            tail = f"[killed, {dur}s]" if killed else f"[exit {rc}, {dur}s]"
            body = (file_txt.rstrip() + "\n" + tail) if file_txt is not None else tail
            turns.append({"role": "tool_result", "name": tname, "content": body})
        elif kind == "tool_error":
            tname = str(ev.get("tool") or "bash")
            turns.append(
                {
                    "role": "tool_result",
                    "name": tname,
                    "content": str(ev.get("error") or "[tool_error]"),
                }
            )
        elif kind == "assistant":
            entry = {"role": "assistant", "content": str(ev.get("text") or "")}
            if pending_thinking:
                entry["thinking"] = "\n\n".join(pending_thinking)
                pending_thinking.clear()
            turns.append(entry)
    return turns


def build_done_sse_payload(
    *,
    session_id: str,
    scopes: list[dict[str, str]],
    web_search_enabled: bool,
    mode_name: str,
    refused: bool,
    model: str,
    eval_telemetry: dict[str, Any],
    trace_steps: list[dict[str, Any]],
) -> dict[str, Any]:
    """Assemble final SSE `done` payload combining UI fields and lossless eval telemetry."""
    return {
        "session_id": session_id,
        "scopes": scopes,
        "scope_locked": True,
        "web_search_enabled": bool(web_search_enabled),
        "mode": mode_name,
        "refused": refused,
        "model": model,
        "served_model": eval_telemetry["served_model"],
        "served_models": eval_telemetry["served_models"],
        "stop_reason": eval_telemetry["stop_reason"],
        "had_incomplete": eval_telemetry["had_incomplete"],
        "usage": eval_telemetry["usage"],
        "tokens_estimated": eval_telemetry["tokens_estimated"],
        "model_latency_s": eval_telemetry["model_latency_s"],
        "throttle_waits": eval_telemetry["throttle_waits"],
        "throttle_wait_s": eval_telemetry["throttle_wait_s"],
        "wall_clock_s": eval_telemetry["wall_clock_s"],
        "turns": eval_telemetry["turns"],
        "tool_calls": eval_telemetry["tool_calls"],
        "eval_telemetry": eval_telemetry,
        "trace_steps": trace_steps,
    }


__all__ = [
    "build_done_sse_payload",
    "build_eval_trace_turns",
    "build_turn_metrics_and_telemetry",
    "extract_turn_journal_telemetry",
    "resolve_pricing_per_token",
    "snapshot_journal_line_count",
]
