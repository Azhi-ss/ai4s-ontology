"""Shared SSE formatting, citation extraction, scope guards, and offline command helpers for QA engine."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

from workbench.meta_schema.evidence_mappers import apply_evidence_annotations_to_bundle
from workbench.meta_schema.models import OntologyBundle
from workbench.qa_engine.graph_explorer import (
    _iter_terms,
    _resolve_evidence_list,
    clean_source_note,
    is_placeholder_source,
)
from workbench.qa_engine.llm_config import RuntimeLlmConfig

_CITE_CODE_RE = re.compile(
    r"\[([A-Za-z0-9_:-]+)\s@\s([^\]]+)\]|\[[^\]|@]+?\s·\s([A-Za-z0-9_:-]+)(?:\s*((?:@|\|)[^\]]*))?\]"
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
    """Validate (domain_id, version) against WORKBENCH_ALLOWED_SCOPES; return effective version."""
    raw = allowed_raw if allowed_raw is not None else os.environ.get("WORKBENCH_ALLOWED_SCOPES")
    allowed = parse_allowed_scopes(raw)
    if not allowed:
        return version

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


def _load_bundle_for_scope(data_dir: Path, domain_id: str, version: str | None) -> OntologyBundle | None:
    ddir = data_dir / "domains" / domain_id
    if not ddir.is_dir():
        return None
    ver = (version or "").strip()
    if not ver:
        dmeta_path = ddir / "domain.json"
        if not dmeta_path.is_file():
            return None
        try:
            ver = str(json.loads(dmeta_path.read_text(encoding="utf-8")).get("head_version") or "")
        except Exception:
            return None
    if not ver:
        return None
    bpath = ddir / "releases" / ver / "bundle.json"
    if not bpath.is_file():
        return None
    try:
        loaded = OntologyBundle.model_validate_json(bpath.read_text(encoding="utf-8"))
        apath = ddir / "evidence-annotations" / f"{ver}.json"
        annotations: dict[str, Any] | None = None
        if apath.is_file():
            annotations = json.loads(apath.read_text(encoding="utf-8"))
        if annotations is not None or any(
            ev.source_id == "S0"
            for coll in (
                loaded.entity_types,
                loaded.relation_types,
                loaded.properties,
                loaded.parameter_catalog,
            )
            for t in coll
            for ev in t.evidence
        ):
            loaded = apply_evidence_annotations_to_bundle(loaded, annotations)
        return loaded
    except Exception:
        return None


def _extract_term_citation(
    bundle: OntologyBundle,
    placeholder_ids: set[str],
    doi_by_src: dict[str, str],
    active_map: dict[str, tuple[str, Any]],
    code: str,
) -> dict[str, Any] | None:
    if code not in active_map:
        return None
    kind, term = active_map[code]
    ev_list = [
        ev
        for ev in _resolve_evidence_list(term, doi_by_src)
        if ev.get("source_id") not in placeholder_ids
    ]
    clean_note = clean_source_note(term.source_note, placeholder_ids)
    if not ev_list and not clean_note:
        return None
    ev0 = ev_list[0] if ev_list else {}
    quote_val = ev0.get("quote") or ""
    quote_kind_val = (
        ev0.get("quote_kind") or "verbatim_quote"
        if quote_val
        else "source_summary"
    )
    return {
        "code": term.code,
        "name": term.name,
        "kind": kind,
        "domain_id": bundle.domain_id,
        "version": bundle.version,
        "definition": term.definition,
        "source_id": ev0.get("source_id") or "",
        "doi": ev0.get("doi"),
        "location": ev0.get("location") or "",
        "quote": quote_val,
        "quote_kind": quote_kind_val,
        "source_note": clean_note,
    }


def _index_bundle_for_citations(
    bundle: OntologyBundle,
) -> tuple[OntologyBundle, set[str], dict[str, str], dict[str, tuple[str, Any]]]:
    p_ids = {s.id for s in bundle.sources if is_placeholder_source(s)}
    doi_map = {s.id: s.doi for s in bundle.sources if s.doi}
    active_map = {t.code: (k, t) for k, t in _iter_terms(bundle, include_deprecated=False)}
    return bundle, p_ids, doi_map, active_map


def load_bundle_citations(
    data_dir: Path,
    codes: list[str],
    preferred_domain: str = "",
    *,
    scopes: list[dict[str, str]] | None = None,
    code_hints: dict[str, list[tuple[str, str]]] | None = None,
) -> list[dict[str, Any]]:
    if not codes:
        return []
    wanted = list(dict.fromkeys(codes))

    if scopes:
        loaded_bundles: list[OntologyBundle] = []
        for sc in scopes:
            did = str(sc.get("domain_id") or "").strip()
            ver = str(sc.get("version") or "").strip()
            if not did:
                continue
            b = _load_bundle_for_scope(data_dir, did, ver)
            if b is not None:
                loaded_bundles.append(b)
        if not loaded_bundles:
            return []

        bundle_indices = [_index_bundle_for_citations(b) for b in loaded_bundles]
        found: list[dict[str, Any]] = []
        seen_pairs: set[tuple[str, str, str]] = set()
        for code in wanted:
            hints = (code_hints or {}).get(code) or []

            def _bundle_priority(
                entry: tuple[OntologyBundle, set[str], dict[str, str], dict[str, tuple[str, Any]]]
            ) -> int:
                b = entry[0]
                for h_dom, h_ver in hints:
                    if h_dom and h_ver and b.domain_id == h_dom and b.version == h_ver:
                        return 0
                for h_dom, h_ver in hints:
                    if h_dom and b.domain_id == h_dom:
                        return 1
                    if h_ver and b.version == h_ver:
                        return 1
                return 2

            for b, p_ids, doi_map, active_map in sorted(bundle_indices, key=_bundle_priority):
                pair_key = (b.domain_id, b.version, code)
                if pair_key in seen_pairs:
                    break
                cite = _extract_term_citation(b, p_ids, doi_map, active_map, code)
                if cite is not None:
                    seen_pairs.add(pair_key)
                    found.append(cite)
                    break
        return found

    domains_dir = data_dir / "domains"
    if not domains_dir.is_dir():
        return []

    ordered_doms = sorted(
        [d for d in domains_dir.iterdir() if d.is_dir()],
        key=lambda d: (0 if d.name == preferred_domain else 1, d.name),
    )
    found_legacy: list[dict[str, Any]] = []
    seen: set[str] = set()

    for ddir in ordered_doms:
        bundle = _load_bundle_for_scope(data_dir, ddir.name, None)
        if bundle is None:
            continue
        b, p_ids, doi_map, active_map = _index_bundle_for_citations(bundle)
        for code in wanted:
            if code in seen:
                continue
            cite = _extract_term_citation(b, p_ids, doi_map, active_map, code)
            if cite is not None:
                seen.add(code)
                found_legacy.append(cite)
    return found_legacy


def extract_cited_codes_with_hints(
    answer_text: str, trace_outputs: list[str]
) -> tuple[list[str], dict[str, list[tuple[str, str]]]]:
    """Extract cited term codes plus optional (domain_id, version) attribution hints."""
    codes: list[str] = []
    hints: dict[str, list[tuple[str, str]]] = {}

    # Collect (domain_id, version) hints from structured CLI JSON outputs
    for blob in trace_outputs:
        raw = (blob or "").strip()
        start_idx = raw.find("{")
        if start_idx < 0:
            continue
        end_idx = raw.rfind("}")
        if end_idx <= start_idx:
            continue
        try:
            parsed = json.loads(raw[start_idx : end_idx + 1])
        except json.JSONDecodeError:
            continue
        if not isinstance(parsed, dict):
            continue
        def _collect_dict_hints(obj: dict[str, Any]) -> None:
            dom = str(obj.get("domain_id") or "").strip()
            ver = str(obj.get("version") or "").strip()
            for hit in obj.get("hits") or []:
                if isinstance(hit, dict) and isinstance(hit.get("code"), str):
                    h_dom = str(hit.get("domain_id") or dom).strip()
                    h_ver = str(hit.get("version") or ver).strip()
                    c_h = hit["code"].strip()
                    if c_h and h_dom:
                        b_h = hints.setdefault(c_h, [])
                        if (h_dom, h_ver) not in b_h:
                            b_h.append((h_dom, h_ver))
            if dom:
                found_in_obj: list[str] = []
                if isinstance(obj.get("code"), str):
                    found_in_obj.append(obj["code"])
                for rel_item in (obj.get("related_domain_items") or []) + (
                    obj.get("related_terms") or []
                ):
                    if isinstance(rel_item, dict) and isinstance(rel_item.get("code"), str):
                        found_in_obj.append(rel_item["code"])
                for p_item in (
                    (obj.get("paths") or [])
                    + (obj.get("sample_paths") or [])
                    + (obj.get("schema_constraint_paths") or [])
                ):
                    if isinstance(p_item, dict):
                        for nd in p_item.get("nodes") or []:
                            if isinstance(nd, dict) and isinstance(nd.get("code"), str):
                                found_in_obj.append(nd["code"])
                for c in found_in_obj:
                    c_clean = c.strip()
                    if c_clean:
                        bucket = hints.setdefault(c_clean, [])
                        if (dom, ver) not in bucket:
                            bucket.append((dom, ver))
            for sub_key in ("items", "results", "scopes", "graphs"):
                for sub in obj.get(sub_key) or []:
                    if isinstance(sub, dict):
                        _collect_dict_hints(sub)

        _collect_dict_hints(parsed)

    for m in _CITE_CODE_RE.finditer(answer_text or ""):
        code = (m.group(1) or m.group(3) or "").strip()
        if not code:
            continue
        if code not in codes:
            codes.append(code)
        if m.group(1) and m.group(2):
            ver_part = m.group(2).split("|", 1)[0].strip()
            if ver_part:
                bucket = hints.setdefault(code, [])
                if ("", ver_part) not in bucket:
                    bucket.append(("", ver_part))
        elif m.group(3) and m.group(4) and m.group(4).lstrip().startswith("@"):
            ver_part = m.group(4).lstrip()[1:].split("|", 1)[0].strip()
            if ver_part:
                bucket = hints.setdefault(code, [])
                if ("", ver_part) not in bucket:
                    bucket.append(("", ver_part))

    if not codes:
        for blob in trace_outputs:
            for m in re.finditer(r'"code"\s*:\s*"([A-Za-z0-9_:-]+)"', blob):
                c = m.group(1)
                if c not in codes:
                    codes.append(c)
                if len(codes) >= 8:
                    break
    return codes[:16], hints


def extract_cited_codes(answer_text: str, trace_outputs: list[str]) -> list[str]:
    codes, _ = extract_cited_codes_with_hints(answer_text, trace_outputs)
    return codes[:12]


def infer_refusal(answer_text: str, citations: list[dict[str, Any]]) -> bool:
    return any(answer_text.startswith(m) for m in ("拒答", "当前本体版本未收录")) or (
        any(m in answer_text for m in _REFUSAL_WORDS) and not citations
    )


def format_evidence_ref(ev: dict[str, Any], source_note: str) -> str:
    src_id = str(ev.get("source_id") or "").strip()
    doi = str(ev.get("doi") or "").strip()
    if src_id.upper() == "S0" and not doi:
        src_id = ""
    if doi and src_id:
        return f"{src_id}/{doi}"
    if doi:
        return doi
    if src_id:
        return src_id
    return clean_source_note(source_note, {"S0"}).strip()


def plan_offline_queries(
    data_dir: Path, domain_id: str, version: str, question: str
) -> list[tuple[str, str]]:
    """Plan deterministic (command, description) bash calls for one locked graph scope."""
    effective_ver = enforce_scope_allowed(domain_id, version) or version
    q_clean = (question or "").strip()
    bpath = data_dir / "domains" / domain_id / "releases" / effective_ver / "bundle.json"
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

    ver_flag = f" --version {effective_ver}" if effective_ver else ""
    planned: list[tuple[str, str]] = []
    if len(matched_codes) >= 2:
        planned.append(
            (
                f"python -m workbench.cli query paths --domain {domain_id}{ver_flag} --start {matched_codes[0]} --target {matched_codes[1]} --max-hops 6",
                f"查询 {domain_id} ({effective_ver}) 从 {matched_codes[0]} 到 {matched_codes[1]} 的允许关系路径",
            )
        )
    if matched_codes:
        planned.append(
            (
                f"python -m workbench.cli query detail --domain {domain_id}{ver_flag} --term {matched_codes[0]}",
                f"查询 {domain_id} ({effective_ver}) 词项 {matched_codes[0]} 的定义与文献依据",
            )
        )
    else:
        search_arg = json.dumps(q_clean[:32], ensure_ascii=False)
        planned.append(
            (
                f"python -m workbench.cli query search --domain {domain_id}{ver_flag} --q {search_arg}",
                f"在 {domain_id} ({effective_ver}) 中检索关键词",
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
        if not did:
            continue
        planned.extend(plan_offline_queries(data_dir, did, ver, question))
    return planned
