"""Shared SSE formatting, scope guards, turn metrics, and offline query planners for QA engine."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from workbench.meta_schema.atlas_v1 import normalize_module_id
from workbench.meta_schema.models import OntologyBundle
from workbench.qa_engine.citation_extractor import (
    extract_cited_codes_with_hints,
    extract_literature_citations,
    extract_turn_citations,
    format_evidence_ref,
    load_bundle_citations,
)
from workbench.qa_engine.graph_explorer import _iter_terms
from workbench.qa_engine.graph_loader import filter_domain_bundle_codes_readonly
from workbench.qa_engine.literature_reader import read_domain_literature_manifest
from workbench.qa_engine.llm_config import RuntimeLlmConfig

_REFUSAL_WORDS = (
    "拒答",
    "未收录",
    "未涉及",
    "未检索到",
    "没有找到",
    "缺乏证据",
    "证据不足",
    "无法回答",
    "无据",
)


def parse_allowed_scopes(raw: str | None) -> list[tuple[str, str]]:
    """Parse WORKBENCH_ALLOWED_SCOPES (comma-separated domain@version tokens)."""
    text = (raw or "").strip()
    if not text:
        return []
    out: list[tuple[str, str]] = []
    for part in text.split(","):
        item = part.strip()
        if not item:
            continue
        if "@" in item:
            did, ver = item.split("@", 1)
            did, ver = did.strip(), ver.strip()
        else:
            did, ver = item, ""
        if did and (did, ver) not in out:
            out.append((did, ver))
    return out


def format_allowed_scopes_summary(allowed: list[tuple[str, str]]) -> str:
    return ", ".join(f"{d}@{v}" if v else d for d, v in allowed)


def enforce_scope_allowed(
    domain_id: str,
    version: str | None,
    allowed_raw: str | None = None,
) -> str | None:
    """Validate (domain_id, version) against WORKBENCH_ALLOWED_SCOPES; fail-closed when set to empty."""
    raw = allowed_raw if allowed_raw is not None else os.environ.get("WORKBENCH_ALLOWED_SCOPES")
    if raw is None:
        return version
    allowed = parse_allowed_scopes(raw)
    if not allowed:
        raise PermissionError(
            "越权查询被拒绝：当前会话未授权任何本体图谱范围（fail-closed）。"
        )

    summary = format_allowed_scopes_summary(allowed)
    matching = [ver for did, ver in allowed if did == domain_id]
    if not matching:
        raise PermissionError(
            f"越权查询被拒绝：图谱 '{domain_id}' 不在当前会话已锁定的范围内。当前已锁定图谱：{summary}"
        )

    explicit_versions = [v for v in matching if v]
    req_ver = (version or "").strip()
    if not req_ver:
        return explicit_versions[0] if explicit_versions else None
    if explicit_versions and req_ver not in explicit_versions:
        raise PermissionError(
            f"越权查询被拒绝：版本 '{domain_id}@{req_ver}' 不在当前会话已锁定的范围内。当前已锁定图谱：{summary}"
        )
    return req_ver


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
    graph_calls: int = 0,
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
        "graph_calls": graph_calls,
        "tool_calls": bash_calls + graph_calls,
        "turn": turn,
        "model_calls": model_calls,
        "cost_usd": cost,
        "estimated_cost_usd": cost,
    }


def infer_refusal(answer_text: str, citations: list[dict[str, Any]]) -> bool:
    return any(
        answer_text.startswith(m)
        for m in ("拒答", "当前本体版本未收录", "当前所选领域的入库文献未涉及")
    ) or (any(m in answer_text for m in _REFUSAL_WORDS) and not citations)


def plan_offline_queries(
    data_dir: Path, domain_id: str, version: str, question: str, *, module_id: str = ""
) -> list[tuple[str, str]]:
    """Plan deterministic (command, description) bash calls for one locked graph scope."""
    effective_ver = enforce_scope_allowed(domain_id, version) or version
    q_clean = (question or "").strip()
    bpath = data_dir / "domains" / domain_id / "releases" / effective_ver / "bundle.json"
    bundle = OntologyBundle.model_validate_json(bpath.read_text(encoding="utf-8"))
    # OW-34: Always search across the entire unified material graph (all M1–M8 partitions),
    # even when a legacy session carries a historical `module_id`.
    _ = normalize_module_id(module_id)
    allowed_codes: set[str] | None = None
    q_low = q_clean.lower()
    matched_hits: list[tuple[int, int, str, str]] = []
    seen_codes: set[str] = set()
    for kind, term in sorted(
        _iter_terms(bundle, include_deprecated=False),
        key=lambda x: (0 if x[0] == "entity" else 1 if x[0] == "relation" else 2, -len(x[1].name)),
    ):
        if allowed_codes is not None and term.code not in allowed_codes:
            continue
        pos = -1
        matched_len = 0
        if len(term.code) >= 3 and term.code.lower() in q_low:
            pos = q_low.find(term.code.lower())
            matched_len = len(term.code)
        elif len(term.name) >= 2 and term.name.lower() in q_low:
            pos = q_low.find(term.name.lower())
            matched_len = len(term.name)
        if pos >= 0 and term.code not in seen_codes:
            # Skip generic sub-terms already fully covered inside a longer matched needle span
            if any(
                other_pos <= pos and other_pos + other_len >= pos + matched_len
                for other_pos, other_len, _, other_kind in matched_hits
                if other_kind == kind
            ):
                continue
            seen_codes.add(term.code)
            matched_hits.append((pos, matched_len, term.code, kind))

    matched_hits.sort(key=lambda item: (0 if item[3] == "entity" else 1, item[0], -item[1]))
    entity_codes = [code for _, _, code, kind in matched_hits if kind == "entity"]
    matched_codes = entity_codes if entity_codes else [code for _, _, code, _ in matched_hits]

    ver_flag = f" --version {effective_ver}" if effective_ver else ""
    planned: list[tuple[str, str]] = []
    if len(matched_codes) >= 2:
        for src_c, dst_c in list(zip(matched_codes, matched_codes[1:]))[:4]:
            planned.append(
                (
                    f"python -m workbench.cli query paths --domain {domain_id}{ver_flag} --start {src_c} --target {dst_c} --max-hops 6",
                    f"查询 {domain_id} ({effective_ver}) 从 {src_c} 到 {dst_c} 的允许关系路径",
                )
            )
    if matched_codes:
        for mc in matched_codes[:5]:
            planned.append(
                (
                    f"python -m workbench.cli query detail --domain {domain_id}{ver_flag} --term {mc} --full",
                    f"查询 {domain_id} ({effective_ver}) 词项 {mc} 的定义与文献依据",
                )
            )
    else:
        search_arg = json.dumps(q_clean[:32], ensure_ascii=False)
        planned.append(
            (
                f"python -m workbench.cli query search --domain {domain_id}{ver_flag} --q {search_arg} --full",
                f"在 {domain_id} ({effective_ver}) 中检索关键词",
            )
        )
        manifest = read_domain_literature_manifest(data_dir, domain_id)
        if manifest is not None:
            q_low = q_clean.lower()
            matched_sid: str | None = None
            for entry in manifest.entries:
                if entry.inclusion_status != "included":
                    continue
                if (
                    entry.source_id.lower() in q_low
                    or (entry.doi and entry.doi.lower() in q_low)
                    or (len(entry.code_number) >= 3 and entry.code_number.lower() in q_low)
                ):
                    matched_sid = entry.source_id
                    break
            if matched_sid:
                sid_arg = json.dumps(matched_sid, ensure_ascii=False)
                planned.append(
                    (
                        f"python -m workbench.cli query paper --domain {domain_id}{ver_flag} --source-id {sid_arg}",
                        f"精读 {domain_id} 正式计入文献 {matched_sid} 目录与原文段落",
                    )
                )
    return planned


def plan_offline_queries_for_scopes(
    data_dir: Path,
    scopes: list[dict[str, str]],
    question: str,
) -> list[tuple[str, str]]:
    """Plan deterministic sandboxed CLI queries across all 1..N locked scopes."""
    planned: list[tuple[str, str]] = []
    for sc in scopes:
        did = str(sc.get("domain_id") or "").strip()
        ver = str(sc.get("version") or "").strip()
        mid = str(sc.get("module_id") or "").strip()
        if not did:
            continue
        planned.extend(plan_offline_queries(data_dir, did, ver, question, module_id=mid))
    return planned


__all__ = [
    "approx_tokens",
    "compute_turn_metrics",
    "enforce_scope_allowed",
    "extract_cited_codes_with_hints",
    "extract_literature_citations",
    "extract_turn_citations",
    "format_allowed_scopes_summary",
    "format_evidence_ref",
    "infer_refusal",
    "load_bundle_citations",
    "parse_allowed_scopes",
    "plan_offline_queries",
    "plan_offline_queries_for_scopes",
    "sse_frame",
]
