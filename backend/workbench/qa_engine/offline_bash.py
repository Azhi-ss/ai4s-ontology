"""Shared SSE formatting, citation extraction, and offline command helpers for QA engine."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from workbench.meta_schema.models import OntologyBundle
from workbench.qa_engine.graph_explorer import (
    _iter_terms,
    _resolve_evidence_list,
    is_placeholder_source,
)
from workbench.qa_engine.llm_config import RuntimeLlmConfig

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
    cached_tokens: int = 0,
    reasoning_tokens: int = 0,
    turn: int = 0,
    model_calls: int = 0,
    cost_usd: float | None = None,
) -> dict[str, Any]:
    ctx_win = max(runtime_llm.context_window, 1024)
    used_pct = round(min(100.0, context_tokens * 100.0 / ctx_win), 2)
    cost: float | None = cost_usd
    if cost is None and runtime_llm.pricing_known:
        cost = round(
            (tokens_in / 1_000_000.0) * float(runtime_llm.input_cost_per_1m or 0.0)
            + (tokens_out / 1_000_000.0) * float(runtime_llm.output_cost_per_1m or 0.0),
            6,
        )
    return {
        "tokens_in": tokens_in,
        "tokens_out": tokens_out,
        "cached_tokens": cached_tokens,
        "reasoning_tokens": reasoning_tokens,
        "context_tokens": context_tokens,
        "context_used_pct": used_pct,
        "context_window": ctx_win,
        "elapsed_sec": round(elapsed_sec, 2),
        "bash_calls": bash_calls,
        "turn": turn,
        "model_calls": model_calls,
        "cost_usd": cost,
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


def format_evidence_ref(ev: dict[str, Any], source_note: str) -> str:
    if ev.get("doi") and ev.get("source_id"):
        return f"{ev['source_id']}/{ev['doi']}"
    return str(ev.get("source_id") or source_note or "").strip()


def plan_offline_queries(
    data_dir: Path, domain_id: str, version: str, question: str
) -> list[tuple[str, str]]:
    """Plan deterministic (command, description) bash calls for scripted offline mode."""
    q_clean = (question or "").strip()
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

    planned: list[tuple[str, str]] = []
    if len(matched_codes) >= 2:
        planned.append(
            (
                f"python -m workbench.cli query paths --domain {domain_id} --start {matched_codes[0]} --target {matched_codes[1]} --max-hops 6",
                f"查询 {domain_id} 领域从 {matched_codes[0]} 到 {matched_codes[1]} 的允许关系路径",
            )
        )
    if matched_codes:
        planned.append(
            (
                f"python -m workbench.cli query detail --domain {domain_id} --term {matched_codes[0]}",
                f"查询 {domain_id} 领域词项 {matched_codes[0]} 的定义与文献依据",
            )
        )
    else:
        search_arg = json.dumps(q_clean[:32], ensure_ascii=False)
        planned.append(
            (
                f"python -m workbench.cli query search --domain {domain_id} --q {search_arg}",
                f"在 {domain_id} 领域中检索关键词",
            )
        )
    return planned
