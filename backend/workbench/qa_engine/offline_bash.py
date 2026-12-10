"""Shared SSE formatting, citation extraction, scope guards, and offline command helpers for QA engine."""

from __future__ import annotations

from dataclasses import dataclass
import json
import os
import re
from pathlib import Path
from typing import Any

from workbench.config import DEFAULT_CORPUS_DIR
from workbench.meta_schema.evidence_mappers import apply_evidence_annotations_to_bundle
from workbench.meta_schema.models import LiteratureAlignmentManifest, LiteratureManifestEntry, OntologyBundle
from workbench.meta_schema.verbatim_matcher import (
    VerbatimAmbiguityError,
    locate_quote_in_document,
    normalize_doi_string,
)
from workbench.qa_engine.graph_explorer import (
    _iter_terms,
    _resolve_evidence_list,
    clean_source_note,
    is_placeholder_source,
)
from workbench.qa_engine.literature_reader import (
    _build_structured_blocks_and_toc,
    _load_parsed_doc_for_entry,
    _match_location_to_block_index,
    build_pdf_unavailable_reason,
    entry_has_pdf,
    extract_pdf_page_from_location,
    infer_source_format,
    read_domain_literature_manifest,
)
from workbench.qa_engine.llm_config import RuntimeLlmConfig

_CITE_CODE_RE = re.compile(
    r"\[(?!(?:文献|论文|原文)\s*[:：])([A-Za-z0-9_:-]+)\s@\s([^\]]+)\]|\[(?!(?:文献|论文|原文)\s*[:：])[^\]|@]+?\s·\s([A-Za-z0-9_:-]+)(?:\s*((?:@|\|)[^\]]*))?\]"
)
_LIT_TAG_RE = re.compile(
    r"\[(?:(?:文献|论文|原文)\s*[:：]\s*)?([A-Za-z0-9_.:-]+)(?:\s*@\s*([^\]|]+))?\s*\|\s*([^\]]+)\]"
)
_QUOTED_SPAN_RE = re.compile(
    r"“([^”\n]{14,900})”|\"([^\"\n]{14,900})\""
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


@dataclass(frozen=True)
class _BundleCitationIndex:
    """Indexed bundle metadata for deterministic term citation lookup."""

    bundle: OntologyBundle
    placeholder_ids: set[str]
    doi_by_src: dict[str, str]
    active_map: dict[str, tuple[str, Any]]
    manifest: LiteratureAlignmentManifest | None
    source_name_by_id: dict[str, str]


def _resolve_host_corpus_dir(corpus_dir: Path | None = None) -> Path | None:
    if corpus_dir is not None:
        return corpus_dir
    raw = (
        os.environ.get("ONTOLOGY_CORPUS_DIR", "").strip()
        or os.environ.get("WORKBENCH_CORPUS_DIR", "").strip()
    )
    cand = Path(raw) if raw else DEFAULT_CORPUS_DIR
    return cand if cand.is_dir() else None


def _extract_untouched_verbatim_sentence(text: str, max_chars: int = 360) -> str:
    """Return an untouched contiguous substring from `text` without ever appending an ellipsis (`…`)."""
    raw = (text or "").strip()
    if not raw or len(raw) <= max_chars:
        return raw
    for m in re.finditer(r"[。！？.!?](?=\s|$)", raw):
        end_idx = m.end()
        if 20 <= end_idx <= max_chars:
            return raw[:end_idx]
    return raw


def _lookup_included_manifest_entry(
    manifest: LiteratureAlignmentManifest | None,
    source_id: str,
    doi: str | None,
) -> LiteratureManifestEntry | None:
    if manifest is None:
        return None
    sid = (source_id or "").strip()
    if sid:
        for e in manifest.entries:
            if e.inclusion_status == "included" and (
                sid == e.source_id or sid in e.alias_source_ids or e.code_number.lower() == sid.lower()
            ):
                return e
    norm_d = normalize_doi_string(doi)
    if norm_d:
        for e in manifest.entries:
            if e.inclusion_status == "included" and e.doi and e.doi.strip().lower() == norm_d:
                return e
    return None


def _enrich_citation_with_manifest(
    cite: dict[str, Any],
    manifest: LiteratureAlignmentManifest | None,
    source_name_by_id: dict[str, str],
    corpus_dir: Path | None = None,
) -> dict[str, Any]:
    sid = str(cite.get("source_id") or "").strip()
    doi = cite.get("doi")
    loc = str(cite.get("location") or "").strip()
    entry = _lookup_included_manifest_entry(manifest, sid, doi)
    pdf_page = extract_pdf_page_from_location(loc)
    eff_corpus = _resolve_host_corpus_dir(corpus_dir)

    if entry is not None:
        has_pdf = entry_has_pdf(
            entry,
            eff_corpus,
            verify_disk=eff_corpus is not None,
        )
        fmt = infer_source_format(entry)
        has_parsed = bool(entry.readable and entry.parsed_rel_path)
        return {
            **cite,
            "citation_type": cite.get("citation_type") or "ontology_term",
            "source_id": sid or entry.source_id,
            "canonical_source_id": entry.source_id,
            "title": entry.title,
            "source_title": entry.title,
            "doi": doi or entry.doi,
            "source_format": fmt,
            "has_pdf": has_pdf,
            "pdf_page": pdf_page,
            "has_parsed_text": has_parsed,
            "pdf_unavailable_reason": build_pdf_unavailable_reason(entry, has_pdf),
            "unreadable_reason": entry.unreadable_reason,
        }

    unaligned_title = ""
    if manifest is not None and sid:
        for u in manifest.unaligned_sources:
            if u.source_id == sid:
                unaligned_title = u.title
                break

    fallback_title = unaligned_title or source_name_by_id.get(sid, "")
    return {
        **cite,
        "citation_type": cite.get("citation_type") or "ontology_term",
        "title": fallback_title or None,
        "source_title": fallback_title or None,
        "has_pdf": False if manifest is not None else None,
        "pdf_page": pdf_page,
        "has_parsed_text": False if manifest is not None else None,
    }


def _extract_term_citation(
    idx_entry: _BundleCitationIndex,
    code: str,
    corpus_dir: Path | None = None,
) -> dict[str, Any] | None:
    if code not in idx_entry.active_map:
        return None
    kind, term = idx_entry.active_map[code]
    ev_list = [
        ev
        for ev in _resolve_evidence_list(term, idx_entry.doi_by_src)
        if ev.get("source_id") not in idx_entry.placeholder_ids
    ]
    clean_note = clean_source_note(term.source_note, idx_entry.placeholder_ids)
    if not ev_list and not clean_note:
        return None
    ev0 = ev_list[0] if ev_list else {}
    quote_val = ev0.get("quote") or ""
    quote_kind_val = (
        ev0.get("quote_kind") or "verbatim_quote"
        if quote_val
        else "source_summary"
    )
    base_cite = {
        "code": term.code,
        "name": term.name,
        "kind": kind,
        "domain_id": idx_entry.bundle.domain_id,
        "version": idx_entry.bundle.version,
        "definition": term.definition,
        "source_id": ev0.get("source_id") or "",
        "doi": ev0.get("doi"),
        "location": ev0.get("location") or "",
        "quote": quote_val,
        "quote_kind": quote_kind_val,
        "source_note": clean_note,
    }
    return _enrich_citation_with_manifest(
        base_cite,
        idx_entry.manifest,
        idx_entry.source_name_by_id,
        corpus_dir=corpus_dir,
    )


def _index_bundle_for_citations(
    bundle: OntologyBundle,
    data_dir: Path | None = None,
) -> _BundleCitationIndex:
    p_ids = {s.id for s in bundle.sources if is_placeholder_source(s)}
    doi_map = {s.id: s.doi for s in bundle.sources if s.doi}
    name_map = {s.id: s.name for s in bundle.sources if s.name and s.id not in p_ids}
    active_map = {t.code: (k, t) for k, t in _iter_terms(bundle, include_deprecated=False)}
    manifest = (
        read_domain_literature_manifest(data_dir, bundle.domain_id)
        if data_dir is not None
        else None
    )
    return _BundleCitationIndex(
        bundle=bundle,
        placeholder_ids=p_ids,
        doi_by_src=doi_map,
        active_map=active_map,
        manifest=manifest,
        source_name_by_id=name_map,
    )


def load_bundle_citations(
    data_dir: Path,
    codes: list[str],
    preferred_domain: str = "",
    *,
    scopes: list[dict[str, str]] | None = None,
    code_hints: dict[str, list[tuple[str, str]]] | None = None,
    corpus_dir: Path | None = None,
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

        bundle_indices = [_index_bundle_for_citations(b, data_dir) for b in loaded_bundles]
        found: list[dict[str, Any]] = []
        seen_pairs: set[tuple[str, str, str]] = set()
        for code in wanted:
            hints = (code_hints or {}).get(code) or []

            def _bundle_priority(idx_item: _BundleCitationIndex) -> int:
                b = idx_item.bundle
                for h_dom, h_ver in hints:
                    if h_dom and h_ver and b.domain_id == h_dom and b.version == h_ver:
                        return 0
                for h_dom, h_ver in hints:
                    if h_dom and b.domain_id == h_dom:
                        return 1
                    if h_ver and b.version == h_ver:
                        return 1
                return 2

            for idx_item in sorted(bundle_indices, key=_bundle_priority):
                pair_key = (idx_item.bundle.domain_id, idx_item.bundle.version, code)
                if pair_key in seen_pairs:
                    break
                cite = _extract_term_citation(idx_item, code, corpus_dir=corpus_dir)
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
        idx_item = _index_bundle_for_citations(bundle, data_dir)
        for code in wanted:
            if code in seen:
                continue
            cite = _extract_term_citation(idx_item, code, corpus_dir=corpus_dir)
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


def _extract_quoted_candidates(answer_text: str) -> list[str]:
    """Extract candidate verbatim quoted spans (`“...”`, `\"...\"`, or `> ...` blockquotes) from answer."""
    spans: list[str] = []
    text = answer_text or ""
    for m in _QUOTED_SPAN_RE.finditer(text):
        q = (m.group(1) or m.group(2) or "").strip()
        if len(q) >= 14 and q not in spans:
            spans.append(q)
    for line in text.splitlines():
        if line.lstrip().startswith(">"):
            body = re.sub(r"^\s*>\s*", "", line).strip().strip('“”"\'')
            if len(body) >= 14 and body not in spans:
                spans.append(body)
    return spans[:16]


def extract_literature_citations(
    data_dir: Path,
    answer_text: str,
    trace_outputs: list[str],
    *,
    scopes: list[dict[str, str]] | None = None,
    concept_citations: list[dict[str, Any]] | None = None,
    corpus_dir: Path | None = None,
) -> list[dict[str, Any]]:
    """Extract and deterministically verify fulltext literature passage citations within locked scopes."""
    if not scopes:
        return []

    eff_corpus = _resolve_host_corpus_dir(corpus_dir)

    existing_concepts = list(concept_citations or [])
    # Map (domain_id, canonical_source_id) -> first cited concept (code, name) for optional concept linking
    concept_by_dom_src: dict[tuple[str, str], tuple[str, str]] = {}
    covered_verbatim_keys: set[tuple[str, str, str]] = set()
    active_codes_by_dom: dict[str, set[str]] = {}

    manifests_by_dom: dict[str, tuple[str, LiteratureAlignmentManifest]] = {}
    for sc in scopes:
        did = str(sc.get("domain_id") or "").strip()
        ver = str(sc.get("version") or "").strip()
        if not did or did in manifests_by_dom:
            continue
        mf = read_domain_literature_manifest(data_dir, did)
        if mf is not None:
            manifests_by_dom[did] = (ver or mf.baseline_version, mf)
        bundle = _load_bundle_for_scope(data_dir, did, ver)
        if bundle is not None:
            active_codes_by_dom[did] = {
                t.code for _, t in _iter_terms(bundle, include_deprecated=False)
            }

    if not manifests_by_dom:
        return []

    for c in existing_concepts:
        c_dom = str(c.get("domain_id") or "").strip()
        c_sid = str(c.get("canonical_source_id") or c.get("source_id") or "").strip()
        c_code = str(c.get("code") or "").strip()
        c_name = str(c.get("name") or "").strip()
        if c_dom and c_sid and c_code:
            concept_by_dom_src.setdefault((c_dom, c_sid), (c_code, c_name))
        if (
            c_dom
            and c_sid
            and c.get("quote_kind") == "verbatim_quote"
            and c.get("quote")
        ):
            loc_norm = re.sub(r"\s+", " ", str(c.get("location") or "").strip().lower())
            covered_verbatim_keys.add((c_dom, c_sid, loc_norm))

    # 1. Collect candidate `(domain_id, version, entry)` touched in answer_text or trace_outputs
    candidate_entries: list[tuple[str, str, LiteratureManifestEntry]] = []
    seen_entry_keys: set[tuple[str, str]] = set()

    def _add_candidate(did: str, ver: str, entry: LiteratureManifestEntry) -> None:
        if entry.inclusion_status != "included":
            return
        key = (did, entry.source_id)
        if key not in seen_entry_keys:
            seen_entry_keys.add(key)
            candidate_entries.append((did, ver, entry))

    explicit_tags: list[tuple[str, str, LiteratureManifestEntry, str]] = []
    for m in _LIT_TAG_RE.finditer(answer_text or ""):
        raw_id = (m.group(1) or "").strip()
        raw_scope = (m.group(2) or "").strip()
        raw_loc = (m.group(3) or "").strip()
        if not raw_id:
            continue
        is_explicit_prefix = m.group(0).lstrip("[").startswith(("文献", "论文", "原文"))
        for did, (ver, mf) in manifests_by_dom.items():
            if raw_scope and raw_scope not in (did, ver) and not raw_scope.startswith(f"{did}@"):
                continue
            if not is_explicit_prefix and raw_id in active_codes_by_dom.get(did, set()):
                continue
            entry = _lookup_included_manifest_entry(mf, raw_id, raw_id)
            if entry is not None:
                _add_candidate(did, ver, entry)
                explicit_tags.append((did, ver, entry, raw_loc))
                break

    combined_hay = (answer_text or "") + "\n" + "\n".join(trace_outputs or [])
    combined_low = combined_hay.lower()
    for did, (ver, mf) in manifests_by_dom.items():
        for entry in mf.entries:
            if entry.inclusion_status != "included":
                continue
            if (
                entry.source_id.lower() in combined_low
                or any(a.lower() in combined_low for a in entry.alias_source_ids if len(a) >= 2)
                or (entry.doi and entry.doi.lower() in combined_low)
                or (entry.parsed_rel_path and Path(entry.parsed_rel_path).name.lower() in combined_low)
            ):
                _add_candidate(did, ver, entry)

    for c in existing_concepts:
        c_dom = str(c.get("domain_id") or "").strip()
        c_sid = str(c.get("canonical_source_id") or c.get("source_id") or "").strip()
        if c_dom in manifests_by_dom and c_sid:
            ver, mf = manifests_by_dom[c_dom]
            entry = _lookup_included_manifest_entry(mf, c_sid, c.get("doi"))
            if entry is not None:
                _add_candidate(c_dom, ver, entry)

    if not candidate_entries:
        return []

    doc_cache: dict[tuple[str, str], Any] = {}

    def _get_doc(did: str, entry: LiteratureManifestEntry) -> Any:
        k = (did, entry.source_id)
        if k not in doc_cache:
            doc_cache[k] = _load_parsed_doc_for_entry(data_dir, did, entry)
        return doc_cache[k]

    lit_citations: list[dict[str, Any]] = []
    emitted_keys: set[tuple[str, str, str]] = set(covered_verbatim_keys)

    # 2. Match verbatim quoted passages in answer_text against candidate included parsed/*.md
    quoted_spans = _extract_quoted_candidates(answer_text)
    for q_span in quoted_spans:
        for did, ver, entry in candidate_entries:
            doc = _get_doc(did, entry)
            if doc is None:
                continue
            try:
                vm = locate_quote_in_document(doc, q_span)
            except VerbatimAmbiguityError:
                vm = None
            if vm is None:
                continue
            loc_norm = re.sub(r"\s+", " ", vm.location.strip().lower())
            dedup_key = (did, entry.source_id, loc_norm)
            if dedup_key in emitted_keys:
                break
            emitted_keys.add(dedup_key)
            has_pdf = entry_has_pdf(
                entry, eff_corpus, verify_disk=eff_corpus is not None
            )
            fmt = infer_source_format(entry)
            pdf_page = extract_pdf_page_from_location(vm.location)
            linked = concept_by_dom_src.get((did, entry.source_id))
            lit_citations.append(
                {
                    "citation_type": "literature",
                    "code": linked[0] if linked else "",
                    "linked_code": linked[0] if linked else None,
                    "concept_name": linked[1] if linked else None,
                    "name": entry.title,
                    "title": entry.title,
                    "kind": "literature",
                    "domain_id": did,
                    "version": ver,
                    "source_id": entry.source_id,
                    "canonical_source_id": entry.source_id,
                    "source_title": entry.title,
                    "doi": entry.doi,
                    "location": vm.location,
                    "quote": vm.matched_quote,
                    "quote_kind": "verbatim_quote",
                    "has_pdf": has_pdf,
                    "pdf_page": pdf_page,
                    "has_parsed_text": True,
                    "source_format": fmt,
                    "pdf_unavailable_reason": build_pdf_unavailable_reason(entry, has_pdf),
                }
            )
            break

    # 3. Handle explicit `[文献: source_id @ domain | location]` tags not already covered above
    for did, ver, entry, raw_loc in explicit_tags:
        doc = _get_doc(did, entry)
        resolved_loc = raw_loc
        snippet_quote = ""
        pdf_page = extract_pdf_page_from_location(raw_loc)
        has_parsed = doc is not None and bool(doc.blocks)
        if doc is not None and doc.blocks:
            blocks_list, _toc, _max_p = _build_structured_blocks_and_toc(doc)
            b_idx = _match_location_to_block_index(blocks_list, raw_loc)
            if b_idx is not None and 0 <= b_idx < len(blocks_list):
                blk_hit = blocks_list[b_idx]
                resolved_loc = blk_hit["location"]
                pdf_page = blk_hit["pdf_page"] or pdf_page
                snippet_quote = _extract_untouched_verbatim_sentence(
                    str(blk_hit["text"] or "")
                )
        loc_norm = re.sub(r"\s+", " ", resolved_loc.strip().lower())
        dedup_key = (did, entry.source_id, loc_norm)
        if dedup_key in emitted_keys:
            continue
        emitted_keys.add(dedup_key)
        has_pdf = entry_has_pdf(
            entry, eff_corpus, verify_disk=eff_corpus is not None
        )
        fmt = infer_source_format(entry)
        linked = concept_by_dom_src.get((did, entry.source_id))
        lit_citations.append(
            {
                "citation_type": "literature",
                "code": linked[0] if linked else "",
                "linked_code": linked[0] if linked else None,
                "concept_name": linked[1] if linked else None,
                "name": entry.title,
                "title": entry.title,
                "kind": "literature",
                "domain_id": did,
                "version": ver,
                "source_id": entry.source_id,
                "canonical_source_id": entry.source_id,
                "source_title": entry.title,
                "doi": entry.doi,
                "location": resolved_loc,
                "quote": snippet_quote,
                "quote_kind": "verbatim_quote" if snippet_quote else "source_summary",
                "has_pdf": has_pdf,
                "pdf_page": pdf_page,
                "has_parsed_text": has_parsed,
                "source_format": fmt,
                "pdf_unavailable_reason": build_pdf_unavailable_reason(entry, has_pdf),
            }
        )

    return lit_citations[:12]


def extract_turn_citations(
    data_dir: Path,
    answer_text: str,
    trace_outputs: list[str],
    preferred_domain: str = "",
    *,
    scopes: list[dict[str, str]] | None = None,
    corpus_dir: Path | None = None,
) -> list[dict[str, Any]]:
    """Extract and fuse ontology concept citations and verified fulltext literature citations."""
    cited_codes, code_hints = extract_cited_codes_with_hints(answer_text, trace_outputs)
    concept_cites = load_bundle_citations(
        data_dir,
        cited_codes,
        preferred_domain,
        scopes=scopes,
        code_hints=code_hints,
        corpus_dir=corpus_dir,
    )
    lit_cites = extract_literature_citations(
        data_dir,
        answer_text,
        trace_outputs,
        scopes=scopes,
        concept_citations=concept_cites,
        corpus_dir=corpus_dir,
    )
    return concept_cites + lit_cites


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
                f"python -m workbench.cli query detail --domain {domain_id}{ver_flag} --term {matched_codes[0]} --full",
                f"查询 {domain_id} ({effective_ver}) 词项 {matched_codes[0]} 的定义与文献依据",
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
        if not did:
            continue
        planned.extend(plan_offline_queries(data_dir, did, ver, question))
    return planned
