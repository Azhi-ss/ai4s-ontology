"""Zero-invasive telemetry and SCHEMA.md Turn[] extractor for Ontology Builder evaluation runs.

Reads directly from FreeHand's untouched session artifacts (`log/journal.jsonl`,
`transcript.json`, `.state/meta.json`) without modifying `freehand_runtime/` or
altering baseline execution behavior.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def _load_json_safe(path: Path) -> Any:
    if not path.is_file() or path.is_symlink():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None


def read_journal_entries(session_dir: Path, *, offset: int = 0) -> list[dict[str, Any]]:
    """Read structured entries from `session_dir/log/journal.jsonl`, optionally slicing from `offset`."""
    jpath = session_dir / "log" / "journal.jsonl"
    if not jpath.is_file() or jpath.is_symlink():
        return []
    entries: list[dict[str, Any]] = []
    for idx, line in enumerate(jpath.read_text(encoding="utf-8", errors="replace").splitlines()):
        if idx < offset or not line.strip():
            continue
        try:
            obj = json.loads(line)
            if isinstance(obj, dict):
                entries.append(obj)
        except json.JSONDecodeError:
            continue
    return entries


def count_journal_lines(session_dir: Path) -> int:
    """Return current line count of `session_dir/log/journal.jsonl` for per-turn slicing."""
    jpath = session_dir / "log" / "journal.jsonl"
    if not jpath.is_file() or jpath.is_symlink():
        return 0
    try:
        return len(jpath.read_text(encoding="utf-8", errors="replace").splitlines())
    except OSError:
        return 0


def _read_tool_output_snippet(session_dir: Path, raw_output_path: Any, max_chars: int = 12000) -> str:
    if not isinstance(raw_output_path, str) or not raw_output_path.strip():
        return ""
    cand = Path(raw_output_path)
    if not cand.is_file():
        # Fallback: look up basename under session_dir/log/outputs/
        cand = session_dir / "log" / "outputs" / cand.name
    if not cand.is_file() or cand.is_symlink():
        return ""
    try:
        text = cand.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    if len(text) <= max_chars:
        return text
    half = max_chars // 2
    return text[:half] + f"\n... [truncated {len(text) - max_chars} chars] ...\n" + text[-half:]


def _pretty_args(raw_args: Any) -> str:
    if isinstance(raw_args, dict):
        return json.dumps(raw_args, ensure_ascii=False, indent=2)
    if isinstance(raw_args, str):
        try:
            parsed = json.loads(raw_args)
            return json.dumps(parsed, ensure_ascii=False, indent=2)
        except Exception:  # noqa: BLE001
            return raw_args
    return str(raw_args or "")


def _flatten_chat_content(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for blk in content:
            if isinstance(blk, str):
                parts.append(blk)
            elif isinstance(blk, dict):
                txt = blk.get("text") or blk.get("content")
                if isinstance(txt, str) and txt:
                    parts.append(txt)
        return "\n".join(parts)
    return str(content or "")


def build_schema_turns(
    session_dir: Path,
    *,
    journal_entries: list[dict[str, Any]] | None = None,
    max_tool_chars: int = 12000,
) -> list[dict[str, Any]]:
    """Build `SCHEMA.md` Turn[] list (`system|user|assistant|tool_call|tool_result`).

    Prefers `transcript.json` (which preserves exact tool call arguments and tool result bodies
    for both `bash` and native `extra_tools`), enriched with `journal.jsonl` reasoning/tool metadata
    and falls back to `journal.jsonl` when `transcript.json` is unavailable.
    """
    tr = _load_json_safe(session_dir / "transcript.json")
    items = tr.get("items") if isinstance(tr, dict) and isinstance(tr.get("items"), list) else None

    if items:
        turns: list[dict[str, Any]] = []
        call_name_by_id: dict[str, str] = {}
        for item in items:
            if not isinstance(item, dict):
                continue
            role = str(item.get("role") or "").strip()
            if role == "system":
                txt = _flatten_chat_content(item.get("content"))
                if txt:
                    turns.append({"role": "system", "content": txt})
            elif role == "user":
                txt = _flatten_chat_content(item.get("content"))
                if txt.startswith("[harness] turn ") and "| context " in txt:
                    # Skip repetitive per-turn status line noise in trace viewer
                    continue
                turns.append({"role": "user", "content": txt})
            elif role == "assistant":
                txt = _flatten_chat_content(item.get("content"))
                thinking = item.get("reasoning_content") or item.get("thinking")
                tool_calls = item.get("tool_calls") if isinstance(item.get("tool_calls"), list) else []
                if txt.strip():
                    turn_obj: dict[str, Any] = {"role": "assistant", "content": txt}
                    if isinstance(thinking, str) and thinking.strip():
                        turn_obj["thinking"] = thinking.strip()
                    turns.append(turn_obj)
                    thinking = None
                for tc in tool_calls:
                    if not isinstance(tc, dict):
                        continue
                    fn = tc.get("function") if isinstance(tc.get("function"), dict) else {}
                    tname = str(fn.get("name") or tc.get("name") or "tool")
                    targs = fn.get("arguments") if "arguments" in fn else tc.get("arguments")
                    cid = str(tc.get("id") or tc.get("call_id") or "")
                    if cid:
                        call_name_by_id[cid] = tname
                    tc_turn: dict[str, Any] = {
                        "role": "tool_call",
                        "name": tname,
                        "content": _pretty_args(targs),
                    }
                    if isinstance(thinking, str) and thinking.strip():
                        tc_turn["thinking"] = thinking.strip()
                        thinking = None
                    turns.append(tc_turn)
            elif role == "tool":
                cid = str(item.get("tool_call_id") or item.get("call_id") or "")
                tname = call_name_by_id.get(cid) or str(item.get("name") or "tool")
                body = _flatten_chat_content(item.get("content"))
                if len(body) > max_tool_chars:
                    half = max_tool_chars // 2
                    body = body[:half] + f"\n... [truncated {len(body) - max_tool_chars} chars] ...\n" + body[-half:]
                turns.append({"role": "tool_result", "name": tname, "content": body})
        if turns:
            return turns

    # Fallback: reconstruct from journal.jsonl
    entries = journal_entries if journal_entries is not None else read_journal_entries(session_dir)
    turns = []
    pending_thinking: str | None = None
    for rec in entries:
        kind = rec.get("kind")
        if kind == "user":
            turns.append({"role": "user", "content": str(rec.get("text") or "")})
        elif kind == "reasoning":
            rtxt = str(rec.get("text") or "").strip()
            if rtxt:
                pending_thinking = f"{pending_thinking}\n{rtxt}" if pending_thinking else rtxt
        elif kind == "assistant":
            obj: dict[str, Any] = {"role": "assistant", "content": str(rec.get("text") or "")}
            if pending_thinking:
                obj["thinking"] = pending_thinking
                pending_thinking = None
            turns.append(obj)
        elif kind == "tool_call":
            obj = {
                "role": "tool_call",
                "name": str(rec.get("tool") or "tool"),
                "content": _pretty_args(rec.get("args")),
            }
            if pending_thinking:
                obj["thinking"] = pending_thinking
                pending_thinking = None
            turns.append(obj)
        elif kind == "tool_result":
            snippet = _read_tool_output_snippet(session_dir, rec.get("output"), max_chars=max_tool_chars)
            rc = rec.get("exit_code")
            dur = rec.get("duration_s")
            footer = f"\n[exit {rc}, {dur}s]" if rc is not None else ""
            turns.append(
                {
                    "role": "tool_result",
                    "name": str(rec.get("tool") or "tool"),
                    "content": f"{snippet}{footer}".strip(),
                }
            )
        elif kind == "tool_error":
            turns.append(
                {
                    "role": "tool_result",
                    "name": str(rec.get("tool") or "tool"),
                    "content": str(rec.get("error") or "tool_error"),
                }
            )
    return turns


def extract_builder_turn_telemetry(
    session_dir: Path,
    *,
    journal_offset: int = 0,
    wall_clock_s: float | None = None,
    fh_status: str | None = None,
    meta_override: dict[str, Any] | None = None,
    pre_meta_snapshot: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Extract lossless per-turn telemetry from untouched FreeHand artifacts.

    Args:
        session_dir: FreeHand session directory (`.../session`).
        journal_offset: Starting line offset in `log/journal.jsonl` for the evaluated turn.
        wall_clock_s: Measured wall-clock duration of the evaluated turn in seconds.
        fh_status: Optional FreeHand status override (`replied`, `done`, `stopped_max_turns`, etc.).
        meta_override: Optional live `agent.meta` dict (falls back to `.state/meta.json`).
        pre_meta_snapshot: Optional `.state/meta.json` snapshot taken before the turn to compute
            exact `throttle_waits` / `throttle_wait_s` deltas.
    """
    entries = read_journal_entries(session_dir, offset=journal_offset)
    meta = meta_override if isinstance(meta_override, dict) else (_load_json_safe(session_dir / ".state" / "meta.json") or {})
    pre_meta = pre_meta_snapshot if isinstance(pre_meta_snapshot, dict) else {}

    served_models: list[str] = []
    request_models: list[str] = []
    input_tokens = 0
    output_tokens = 0
    cache_read_input_tokens = 0
    cache_creation_input_tokens = 0
    reasoning_output_tokens = 0
    model_latency_s = 0.0
    model_calls = 0
    had_incomplete = False
    incomplete_details: list[Any] = []
    tool_calls = 0
    tool_errors: list[dict[str, Any]] = []
    tool_breakdown: dict[str, int] = {}
    journal_turn_end_status: str | None = None
    first_ts: float | None = None
    last_ts: float | None = None
    turn_nums: set[int] = set()

    for rec in entries:
        ts = rec.get("ts")
        if isinstance(ts, (int, float)):
            if first_ts is None:
                first_ts = float(ts)
            last_ts = float(ts)
        kind = rec.get("kind")
        if kind == "model_call":
            model_calls += 1
            tnum = rec.get("turn")
            if isinstance(tnum, int):
                turn_nums.add(tnum)
            m = rec.get("model")
            if isinstance(m, str) and m.strip() and m.strip() not in served_models:
                served_models.append(m.strip())
            rm = rec.get("request_model")
            if isinstance(rm, str) and rm.strip() and rm.strip() not in request_models:
                request_models.append(rm.strip())
            input_tokens += int(rec.get("input_tokens") or 0)
            output_tokens += int(rec.get("output_tokens") or 0)
            cache_read_input_tokens += int(rec.get("cached_tokens") or 0)
            cache_creation_input_tokens += int(rec.get("cache_write_tokens") or 0)
            reasoning_output_tokens += int(rec.get("reasoning_tokens") or 0)
            model_latency_s += float(rec.get("latency_s") or 0.0)
            inc = rec.get("incomplete")
            if rec.get("status") == "incomplete" or inc:
                had_incomplete = True
                incomplete_details.append(inc or {"reason": "length"})
        elif kind == "tool_call":
            tool_calls += 1
            tname = str(rec.get("tool") or "unknown")
            tool_breakdown[tname] = tool_breakdown.get(tname, 0) + 1
        elif kind == "tool_result":
            rc = rec.get("exit_code")
            killed = bool(rec.get("killed"))
            if (rc is not None and int(rc) != 0) or killed:
                tool_errors.append(
                    {
                        "tool": str(rec.get("tool") or "unknown"),
                        "turn": rec.get("turn"),
                        "exit_code": rc,
                        "killed": killed,
                        "duration_s": rec.get("duration_s"),
                    }
                )
        elif kind == "tool_error":
            tool_errors.append(
                {
                    "tool": str(rec.get("tool") or "unknown"),
                    "turn": rec.get("turn"),
                    "exit_code": -1,
                    "error": str(rec.get("error") or "")[:300],
                }
            )
        elif kind == "turn_end":
            st = rec.get("status")
            if isinstance(st, str) and st.strip():
                journal_turn_end_status = st.strip()

    throttle_waits = max(
        0,
        int(meta.get("throttle_waits") or 0) - int(pre_meta.get("throttle_waits") or 0),
    )
    throttle_wait_s = round(
        max(
            0.0,
            float(meta.get("throttle_wait_s") or 0.0) - float(pre_meta.get("throttle_wait_s") or 0.0),
        ),
        3,
    )

    if wall_clock_s is None:
        if first_ts is not None and last_ts is not None and last_ts >= first_ts:
            computed_wall = round(last_ts - first_ts, 3)
        else:
            computed_wall = round(float(meta.get("elapsed_s") or 0.0), 3)
    else:
        computed_wall = round(float(wall_clock_s), 3)

    resolved_stop = (
        (fh_status or "").strip()
        or journal_turn_end_status
        or (
            "replied"
            if str(meta.get("status") or "") == "idle"
            else str(meta.get("status") or "unknown")
        )
    )
    turns_count = len(turn_nums) if turn_nums else model_calls
    primary_served = served_models[0] if served_models else ""

    usage = {
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "cache_read_input_tokens": cache_read_input_tokens,
        "cache_creation_input_tokens": cache_creation_input_tokens,
        "reasoning_output_tokens": reasoning_output_tokens,
    }
    transcript = build_schema_turns(session_dir)

    return {
        "served_models": served_models,
        "served_model": primary_served,
        "request_models": request_models,
        "usage": usage,
        "model_calls": model_calls,
        "turns": turns_count,
        "tool_calls": tool_calls,
        "tool_breakdown": tool_breakdown,
        "tool_error_count": len(tool_errors),
        "tool_errors": tool_errors,
        "model_latency_s": round(model_latency_s, 3),
        "throttle_waits": throttle_waits,
        "throttle_wait_s": throttle_wait_s,
        "wall_clock_s": computed_wall,
        "stop_reason": resolved_stop,
        "had_incomplete": had_incomplete,
        "incomplete_details": incomplete_details,
        "transcript": transcript,
    }


__all__ = [
    "build_schema_turns",
    "count_journal_lines",
    "extract_builder_turn_telemetry",
    "read_journal_entries",
]
