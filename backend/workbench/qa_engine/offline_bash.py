"""Deterministic sandboxed bash fallback for offline and CI runs."""

from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any, Iterator

from workbench.meta_schema.models import OntologyBundle
from workbench.qa_engine.graph_explorer import (
    _iter_terms,
    _resolve_evidence_list,
    is_placeholder_source,
)
from workbench.qa_engine.llm_config import RuntimeLlmConfig
from workbench.qa_engine.sandbox import run_sandboxed_bash
from workbench.qa_engine.sessions import list_session_draft_files, save_session_turn

_CITE_CODE_RE = re.compile(
    r"\[([A-Za-z0-9_:-]+)\s@\s[^\]]+\]|\[[^\]|@]+?\s·\s([A-Za-z0-9_:-]+)\]"
)
_REFUSAL_WORDS = (
    "拒答",
    "未收录",
    "未检索到",
    "没有找到",
    "缺乏证据",
    "证据不足",
    "无法回答",
    "无据",
)


def sse_frame(event: str, payload: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"


def approx_tokens(text: str) -> int:
    return max(1, len((text or "").encode("utf-8")) // 3)


def compute_turn_metrics(
    *,
    tokens_in: int,
    tokens_out: int,
    context_tokens: int,
    runtime_llm: RuntimeLlmConfig,
    elapsed_sec: float,
    bash_calls: int,
) -> dict[str, Any]:
    ctx_win = max(runtime_llm.context_window, 1024)
    used_pct = round(min(100.0, context_tokens * 100.0 / ctx_win), 2)
    cost: float | None = None
    if runtime_llm.pricing_known:
        cost = round(
            (tokens_in / 1_000_000.0) * float(runtime_llm.input_cost_per_1m or 0.0)
            + (tokens_out / 1_000_000.0) * float(runtime_llm.output_cost_per_1m or 0.0),
            6,
        )
    return {
        "tokens_in": tokens_in,
        "tokens_out": tokens_out,
        "context_used_pct": used_pct,
        "context_window": ctx_win,
        "elapsed_sec": round(elapsed_sec, 2),
        "bash_calls": bash_calls,
        "estimated_cost_usd": cost,
    }


def load_bundle_citations(
    data_dir: Path, codes: list[str], preferred_domain: str
) -> list[dict[str, Any]]:
    if not codes:
        return []
    wanted = list(dict.fromkeys(codes))
    domains_dir = data_dir / "domains"
    if not domains_dir.is_dir():
        return []

    ordered_doms = sorted(
        [d for d in domains_dir.iterdir() if d.is_dir()],
        key=lambda d: (0 if d.name == preferred_domain else 1, d.name),
    )
    found: list[dict[str, Any]] = []
    seen: set[str] = set()

    for ddir in ordered_doms:
        dmeta_path = ddir / "domain.json"
        if not dmeta_path.is_file():
            continue
        try:
            head_ver = str(json.loads(dmeta_path.read_text(encoding="utf-8")).get("head_version") or "")
        except Exception:
            continue
        bpath = ddir / "releases" / head_ver / "bundle.json"
        if not bpath.is_file():
            continue
        try:
            bundle = OntologyBundle.model_validate_json(bpath.read_text(encoding="utf-8"))
        except Exception:
            continue
        placeholder_ids = {s.id for s in bundle.sources if is_placeholder_source(s)}
        doi_by_src = {s.id: s.doi for s in bundle.sources if s.doi}
        active_map = {t.code: (k, t) for k, t in _iter_terms(bundle, include_deprecated=False)}
        for code in wanted:
            if code in seen or code not in active_map:
                continue
            kind, term = active_map[code]
            ev_list = [
                ev
                for ev in _resolve_evidence_list(term, doi_by_src)
                if ev.get("source_id") not in placeholder_ids
            ]
            raw_note = (term.source_note or "").strip()
            clean_note = (
                ""
                if (not raw_note or raw_note in placeholder_ids or "骨架" in raw_note)
                else raw_note
            )
            if not ev_list and not clean_note:
                continue
            seen.add(code)
            ev0 = ev_list[0] if ev_list else {}
            found.append(
                {
                    "code": term.code,
                    "name": term.name,
                    "kind": kind,
                    "domain_id": bundle.domain_id,
                    "version": bundle.version,
                    "definition": term.definition,
                    "source_id": ev0.get("source_id") or "",
                    "doi": ev0.get("doi"),
                    "location": ev0.get("location") or "",
                    "quote": ev0.get("quote") or "",
                    "source_note": clean_note,
                }
            )
    return found


def extract_cited_codes(answer_text: str, trace_outputs: list[str]) -> list[str]:
    codes: list[str] = []
    for m in _CITE_CODE_RE.finditer(answer_text or ""):
        code = (m.group(1) or m.group(2) or "").strip()
        if code and code not in codes:
            codes.append(code)
    if not codes:
        for blob in trace_outputs:
            for m in re.finditer(r'"code"\s*:\s*"([A-Za-z0-9_:-]+)"', blob):
                c = m.group(1)
                if c not in codes:
                    codes.append(c)
                if len(codes) >= 8:
                    break
    return codes[:12]


def infer_refusal(answer_text: str, citations: list[dict[str, Any]]) -> bool:
    return any(answer_text.startswith(m) for m in ("拒答", "当前本体版本未收录")) or (
        any(m in answer_text for m in _REFUSAL_WORDS) and not citations
    )


def _format_ref(ev: dict[str, Any], source_note: str) -> str:
    if ev.get("doi") and ev.get("source_id"):
        return f"{ev['source_id']}/{ev['doi']}"
    return str(ev.get("source_id") or source_note or "").strip()


def run_offline_bash_fallback(
    *,
    data_dir: Path,
    repo_root: Path,
    session_dir: Path,
    session_id: str,
    domain_id: str,
    domain_name: str,
    version: str,
    question: str,
    runtime_llm: RuntimeLlmConfig,
    reason_prefix: str = "",
) -> Iterator[str]:
    """Run sandboxed read-only CLI queries across primary/sibling domains under identical SSE contract."""
    started = time.monotonic()
    q_clean = (question or "").strip()
    tool_steps: list[dict[str, Any]] = []
    trace_outputs: list[str] = []

    bpath = data_dir / "domains" / domain_id / "releases" / version / "bundle.json"
    bundle = OntologyBundle.model_validate_json(bpath.read_text(encoding="utf-8"))
    matched_codes: list[str] = []
    for _k, term in sorted(
        _iter_terms(bundle, include_deprecated=False),
        key=lambda x: len(x[1].name),
        reverse=True,
    ):
        if len(term.code) >= 3 and term.code.lower() in q_clean.lower():
            if term.code not in matched_codes:
                matched_codes.append(term.code)
        elif len(term.name) >= 2 and term.name.lower() in q_clean.lower():
            if term.code not in matched_codes:
                matched_codes.append(term.code)

    commands: list[str] = []
    if len(matched_codes) >= 2:
        commands.append(
            f"python -m workbench.cli query paths --domain {domain_id} --start {matched_codes[0]} --target {matched_codes[1]} --max-hops 6"
        )
    if matched_codes:
        commands.append(
            f"python -m workbench.cli query detail --domain {domain_id} --term {matched_codes[0]}"
        )
    else:
        search_arg = json.dumps(q_clean[:32], ensure_ascii=False)
        commands.append(
            f"python -m workbench.cli query search --domain {domain_id} --q {search_arg}"
        )

    sections: list[str] = []
    for idx, cmd in enumerate(commands, start=1):
        call_id = f"bash_{idx}"
        yield sse_frame("tool_start", {"id": call_id, "tool": "bash", "command": cmd})
        res = run_sandboxed_bash(cmd, data_dir=data_dir, repo_root=repo_root, session_dir=session_dir)
        step = {
            "id": call_id,
            "tool": "bash",
            "command": cmd,
            "status": "done",
            "exit_code": res.exit_code,
            "output": res.output,
            "truncated": res.truncated,
            "duration_ms": res.duration_ms,
        }
        tool_steps.append(step)
        trace_outputs.append(res.output)
        yield sse_frame("tool_end", {k: v for k, v in step.items() if k != "status"})

        try:
            parsed = json.loads(res.output) if res.output.strip().startswith("{") else {}
        except json.JSONDecodeError:
            parsed = {}
        if parsed.get("paths") or parsed.get("schema_constraint_paths"):
            path_rows = parsed.get("paths") or parsed.get("schema_constraint_paths") or []
            p0 = path_rows[0]
            chain = " → ".join(f"[{n['name']} · {n['code']}]" for n in p0.get("nodes", []))
            heading = (
                f"**模式层允许关系路径（本体约束，不是事实，{p0['hops']} 跳）：**"
                if not parsed.get("paths")
                else f"**允许关系多跳路径（{p0['hops']} 跳）：**"
            )
            sections.append(f"{heading}\n{chain}")
        elif parsed.get("found"):
            ev = (parsed.get("evidence") or [{}])[0]
            ref = _format_ref(ev, parsed.get("source_note") or "")
            if ref:
                sections.append(
                    f"- **[{parsed['name']} · {parsed['code']}]**：{parsed.get('definition') or '已受控词项'} [{parsed['code']} @ {bundle.version} | {ref}]"
                )
        elif parsed.get("hits"):
            for h in parsed["hits"][:3]:
                ev_l = h.get("evidence") or []
                ref = _format_ref(ev_l[0] if ev_l else {}, h.get("source_note") or "")
                if ref:
                    sections.append(
                        f"- **[{h['name']} · {h['code']}]**：{h.get('definition') or '已受控词项'} [{h['code']} @ {bundle.version} | {ref}]"
                    )

    # Cross-domain offline check if active domain yielded nothing
    if not sections and (data_dir / "domains").is_dir():
        search_arg = json.dumps(q_clean[:32], ensure_ascii=False)
        for sib in sorted((data_dir / "domains").iterdir()):
            if not sib.is_dir() or sib.name == domain_id or not (sib / "domain.json").is_file():
                continue
            call_id = f"bash_{len(tool_steps) + 1}"
            cmd = f"python -m workbench.cli query search --domain {sib.name} --q {search_arg}"
            yield sse_frame("tool_start", {"id": call_id, "tool": "bash", "command": cmd})
            res = run_sandboxed_bash(cmd, data_dir=data_dir, repo_root=repo_root, session_dir=session_dir)
            step = {
                "id": call_id,
                "tool": "bash",
                "command": cmd,
                "status": "done",
                "exit_code": res.exit_code,
                "output": res.output,
                "truncated": res.truncated,
                "duration_ms": res.duration_ms,
            }
            tool_steps.append(step)
            trace_outputs.append(res.output)
            yield sse_frame("tool_end", {k: v for k, v in step.items() if k != "status"})
            try:
                parsed = json.loads(res.output) if res.output.strip().startswith("{") else {}
            except json.JSONDecodeError:
                parsed = {}
            ver = parsed.get("version") or ""
            for h in (parsed.get("hits") or [])[:3]:
                ev_l = h.get("evidence") or []
                ref = _format_ref(ev_l[0] if ev_l else {}, h.get("source_note") or "")
                if ref:
                    sections.append(
                        f"- **[{h['name']} · {h['code']}]** ({sib.name})：{h.get('definition') or '已受控词项'} [{h['code']} @ {ver} | {ref}]"
                    )
            if sections:
                break

    if not sections:
        answer_text = (
            f"拒答：在 `{domain_name} ({domain_id} @ {version})` 及各注册领域中未检索到与「{q_clean}」匹配且带有效文献/来源依据的受控词项。"
        )
        refused = True
        citations: list[dict[str, Any]] = []
    else:
        prefix = f"{reason_prefix}\n\n" if reason_prefix else ""
        answer_text = prefix + "\n\n".join(sections)
        refused = False
        citations = load_bundle_citations(
            data_dir, extract_cited_codes(answer_text, trace_outputs), domain_id
        )

    for i in range(0, len(answer_text), 24):
        yield sse_frame("delta", {"text": answer_text[i : i + 24]})

    draft_files = list_session_draft_files(session_dir)
    tin = approx_tokens(q_clean)
    tout = approx_tokens(answer_text)
    metrics = compute_turn_metrics(
        tokens_in=tin,
        tokens_out=tout,
        context_tokens=tin + tout,
        runtime_llm=runtime_llm,
        elapsed_sec=time.monotonic() - started,
        bash_calls=len(tool_steps),
    )
    save_session_turn(
        data_dir,
        session_id,
        domain_id=domain_id,
        version=version,
        user_text=q_clean,
        assistant_record={
            "id": f"a_{int(time.time() * 1000)}",
            "content": answer_text,
            "tools": tool_steps,
            "citations": citations,
            "metrics": metrics,
            "refused": refused,
            "mode": "offline_bash_sandbox",
            "model": runtime_llm.model,
            "draft_files": draft_files,
        },
        context_used_pct=metrics["context_used_pct"],
    )
    yield sse_frame("citations", {"citations": citations, "draft_files": draft_files})
    yield sse_frame("metrics", metrics)
    yield sse_frame(
        "done",
        {
            "session_id": session_id,
            "mode": "offline_bash_sandbox",
            "refused": refused,
            "model": runtime_llm.model,
        },
    )
