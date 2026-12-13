"""Fulltext search over included domain literature manifests and parsed Markdown paragraphs."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from workbench.meta_schema.models import OntologyBundle
from workbench.meta_schema.verbatim_matcher import (
    VerbatimAmbiguityError,
    locate_in_text_span,
    normalize_doi_string,
)
from workbench.qa_engine.graph_explorer import (
    _iter_terms,
    _resolve_evidence_list,
    is_placeholder_source,
    load_literature_samples,
    resolve_term_code,
)
from workbench.qa_engine.graph_loader import (
    load_cached_bundle as _read_readonly_bundle,
    safe_domain_dir as _safe_domain_dir,
)

_QUERY_TOKEN_RE = re.compile(r"[A-Za-z0-9_./+-]{2,}|[\u4e00-\u9fff]{2,}")
_STOP_WORDS_ZH = ("请问", "什么", "是多少", "有哪些", "如何", "怎么", "为什么", "的", "与", "和", "及", "在", "中")


from workbench.qa_engine.literature_reader import (
    LiteratureNotFoundError,
    _extract_para_meta,
    _load_parsed_doc_for_entry,
    entry_has_pdf,
    infer_source_format,
    read_domain_literature_manifest,
    resolve_included_manifest_entry,
)


def _tokenize_search_query(query: str) -> list[str]:
    q = (query or "").strip()
    if not q:
        return []
    tokens: list[str] = []
    for raw_tok in _QUERY_TOKEN_RE.findall(q):
        if re.fullmatch(r"[\u4e00-\u9fff]+", raw_tok):
            cleaned = raw_tok
            for sw in _STOP_WORDS_ZH:
                cleaned = cleaned.replace(sw, " ")
            for part in cleaned.split():
                if 2 <= len(part) <= 12 and part not in tokens:
                    tokens.append(part)
                if len(part) > 3:
                    for i in range(len(part) - 1):
                        bg = part[i : i + 2]
                        if bg not in tokens:
                            tokens.append(bg)
        else:
            low = raw_tok.lower()
            if len(low) >= 2 and low not in tokens:
                tokens.append(low)
    return tokens[:20]


def _make_snippet(text: str, pos: int, match_len: int, full: bool, radius: int = 110) -> str:
    if full or len(text) <= radius * 2 + match_len:
        return text
    start = max(0, pos - radius)
    end = min(len(text), pos + match_len + radius)
    prefix = "…" if start > 0 else ""
    suffix = "…" if end < len(text) else ""
    return f"{prefix}{text[start:end].strip()}{suffix}"


def _collect_concept_linked_sources(
    data_dir: Path,
    bundle: OntologyBundle,
    concept_query: str,
    sqlite_path: Path | None = None,
) -> tuple[dict[str, list[dict[str, str]]], set[str]]:
    """Resolve an ontology concept query and return linked `(source_id/doi -> [{code, name}])`."""
    linked_by_sid: dict[str, list[dict[str, str]]] = {}
    linked_dois: set[str] = set()
    code = resolve_term_code(bundle, concept_query, sqlite_path)
    matched_terms = []
    q_low = concept_query.strip().lower()
    for _k, term in _iter_terms(bundle, include_deprecated=False):
        if (code and term.code == code) or (
            not code and (q_low in term.code.lower() or q_low in term.name.lower())
        ):
            matched_terms.append(term)
    if not matched_terms:
        return linked_by_sid, linked_dois

    placeholder_ids = {s.id for s in bundle.sources if is_placeholder_source(s)}
    doi_by_src = {s.id: s.doi for s in bundle.sources if s.doi}
    dom_path = _safe_domain_dir(data_dir, bundle.domain_id)

    for term in matched_terms[:6]:
        c_info = {"code": term.code, "name": term.name}
        for ev in _resolve_evidence_list(term, doi_by_src):
            sid = str(ev.get("source_id") or "").strip()
            if sid and sid not in placeholder_ids:
                bucket = linked_by_sid.setdefault(sid, [])
                if c_info not in bucket:
                    bucket.append(c_info)
            norm_d = normalize_doi_string(ev.get("doi"))
            if norm_d:
                linked_dois.add(norm_d)
                d_bucket = linked_by_sid.setdefault(f"doi:{norm_d}", [])
                if c_info not in d_bucket:
                    d_bucket.append(c_info)
        for smp in load_literature_samples(dom_path):
            tri_hit = any(
                term.name in str(cell) or term.code == str(cell)
                for tri in smp["triples"]
                if isinstance(tri, list)
                for cell in tri
            )
            if tri_hit:
                norm_d = normalize_doi_string(smp.get("doi"))
                if norm_d:
                    linked_dois.add(norm_d)
                    d_bucket = linked_by_sid.setdefault(f"doi:{norm_d}", [])
                    if c_info not in d_bucket:
                        d_bucket.append(c_info)

    return linked_by_sid, linked_dois


def search_included_literature(
    *,
    data_dir: Path,
    scopes: list[tuple[str, str | None]],
    query: str | None = None,
    source_id: str | None = None,
    doi: str | None = None,
    concept: str | None = None,
    limit: int = 12,
    max_matches_per_paper: int = 3,
    full: bool = False,
    sqlite_path: Path | None = None,
) -> dict[str, Any]:
    """Search `included` entries in `literature-manifest.json` and `domains/<domain>/parsed/*.md` across scopes."""
    q_raw = (query or "").strip()
    q_low = q_raw.lower()
    tokens = _tokenize_search_query(q_raw)
    sid_filter = (source_id or "").strip()
    doi_filter_norm = normalize_doi_string(doi) or ((doi or "").strip().lower() or None)
    concept_q = (concept or "").strip()
    eff_limit = max(1, min(int(limit or 12), 60))

    scored_hits: list[tuple[float, dict[str, Any]]] = []

    for did, ver in scopes:
        manifest = read_domain_literature_manifest(data_dir, did)
        if manifest is None:
            continue

        # If caller explicitly asked for an excluded source_id, fail loudly with LiteratureAccessDeniedError,
        # while allowing cross-scope searches to skip scopes that simply do not contain that source_id.
        if sid_filter:
            try:
                _ = resolve_included_manifest_entry(manifest, did, sid_filter)
            except LiteratureNotFoundError:
                continue

        bundle: OntologyBundle | None = None
        if concept_q or ver:
            try:
                bundle = _read_readonly_bundle(data_dir, did, ver)
            except FileNotFoundError:
                bundle = None
        eff_ver = bundle.version if bundle is not None else (ver or manifest.baseline_version)

        linked_map: dict[str, list[dict[str, str]]] = {}
        linked_dois: set[str] = set()
        if concept_q and bundle is not None:
            linked_map, linked_dois = _collect_concept_linked_sources(
                data_dir, bundle, concept_q, sqlite_path
            )
            if not linked_map and not linked_dois:
                continue

        for entry in manifest.entries:
            # Strict invariant: NEVER expose `excluded_pending_review`
            if entry.inclusion_status != "included":
                continue

            if sid_filter:
                sid_low = sid_filter.lower()
                if not (
                    sid_filter == entry.source_id
                    or sid_filter in entry.alias_source_ids
                    or entry.code_number.lower() == sid_low
                ):
                    continue

            if doi_filter_norm:
                e_doi = (entry.doi or "").lower()
                if not e_doi or doi_filter_norm not in e_doi:
                    continue

            linked_concepts: list[dict[str, str]] = []
            if concept_q:
                for cand_key in [entry.source_id, *entry.alias_source_ids]:
                    for c_item in linked_map.get(cand_key, []):
                        if c_item not in linked_concepts:
                            linked_concepts.append(c_item)
                e_doi_norm = normalize_doi_string(entry.doi)
                if e_doi_norm and e_doi_norm in linked_dois:
                    for c_item in linked_map.get(f"doi:{e_doi_norm}", []):
                        if c_item not in linked_concepts:
                            linked_concepts.append(c_item)
                if not linked_concepts:
                    continue

            paper_score = 0.0
            if linked_concepts:
                paper_score += 25.0
            if sid_filter:
                paper_score += 40.0
            if doi_filter_norm:
                paper_score += 35.0

            meta_hay = " ".join(
                [
                    entry.source_id,
                    " ".join(entry.alias_source_ids),
                    entry.code_number,
                    entry.doi or "",
                    entry.title,
                ]
            ).lower()

            if q_low:
                if q_low == entry.source_id.lower() or q_low in [
                    a.lower() for a in entry.alias_source_ids
                ]:
                    paper_score += 50.0
                elif entry.doi and q_low == entry.doi.lower():
                    paper_score += 50.0
                elif q_low in entry.title.lower():
                    paper_score += 24.0
                elif q_low in meta_hay:
                    paper_score += 18.0
                for tok in tokens:
                    if tok.lower() in meta_hay:
                        paper_score += 4.0

            block_matches: list[tuple[float, dict[str, Any]]] = []
            doc = _load_parsed_doc_for_entry(data_dir, did, entry)
            total_blocks = len(doc.blocks) if doc is not None else 0

            if doc is not None and q_low:
                for idx, blk in enumerate(doc.blocks):
                    txt_low = blk.text.lower()
                    sec_low = blk.section_title.lower()
                    b_score = 0.0
                    best_pos = -1
                    best_len = len(q_raw)

                    exact_pos = txt_low.find(q_low)
                    if exact_pos >= 0:
                        b_score += 20.0
                        best_pos = exact_pos
                        best_len = len(q_raw)
                    else:
                        # Also try normalized verbatim matcher for hyphenated/formula phrases
                        if len(q_raw) >= 4:
                            try:
                                span = locate_in_text_span(blk.text, q_raw)
                            except VerbatimAmbiguityError:
                                span = None
                            if span is not None:
                                b_score += 18.0
                                best_pos = span[1]
                                best_len = max(1, span[2] - span[1])

                    matched_tok_count = 0
                    for tok in tokens:
                        t_low = tok.lower()
                        t_pos = txt_low.find(t_low)
                        if t_pos >= 0:
                            matched_tok_count += 1
                            b_score += 3.5
                            if best_pos < 0:
                                best_pos = t_pos
                                best_len = len(tok)
                        elif t_low in sec_low:
                            b_score += 1.5

                    if len(tokens) >= 2 and matched_tok_count >= min(3, len(tokens)):
                        b_score += 6.0

                    if b_score > 0:
                        para_label, _pno, pdf_page = _extract_para_meta(blk)
                        snip = _make_snippet(
                            blk.text,
                            max(0, best_pos),
                            best_len,
                            full,
                        )
                        block_matches.append(
                            (
                                b_score,
                                {
                                    "block_index": idx,
                                    "section_title": blk.section_title,
                                    "para_label": para_label,
                                    "location": blk.location,
                                    "pdf_page": pdf_page,
                                    "page_marker": f"[Page {pdf_page}]" if pdf_page else None,
                                    "snippet": snip,
                                },
                            )
                        )

            block_matches.sort(key=lambda pair: (-pair[0], pair[1]["block_index"]))
            top_matches = [
                m[1] for m in block_matches[: (10 if full else max_matches_per_paper)]
            ]
            if block_matches:
                paper_score += block_matches[0][0] + min(8.0, len(block_matches) * 0.8)

            if q_low and paper_score <= 0:
                continue

            # If matched by concept/metadata without keyword hit, include opening paragraph preview if available
            if not top_matches and doc is not None and doc.blocks and (concept_q or sid_filter or doi_filter_norm):
                b0 = doc.blocks[0]
                para_label0, _pno0, pdf_page0 = _extract_para_meta(b0)
                top_matches = [
                    {
                        "block_index": 0,
                        "section_title": b0.section_title,
                        "para_label": para_label0,
                        "location": b0.location,
                        "pdf_page": pdf_page0,
                        "page_marker": f"[Page {pdf_page0}]" if pdf_page0 else None,
                        "snippet": _make_snippet(b0.text, 0, 20, full),
                    }
                ]

            fmt = infer_source_format(entry)
            has_pdf = entry_has_pdf(entry)
            hit_obj: dict[str, Any] = {
                "domain_id": did,
                "version": eff_ver,
                "source_id": entry.source_id,
                "code_number": entry.code_number,
                "title": entry.title,
                "doi": entry.doi,
                "kind": entry.kind,
                "source_format": fmt,
                "has_pdf": has_pdf,
                "has_parsed_text": bool(doc is not None and total_blocks > 0),
                "readable": entry.readable,
                "total_blocks": total_blocks,
                "match_count_in_paper": len(block_matches),
                "matches": top_matches,
            }
            if entry.alias_source_ids:
                hit_obj["alias_source_ids"] = entry.alias_source_ids
            if linked_concepts:
                hit_obj["linked_concepts"] = linked_concepts
            if not entry.readable and entry.unreadable_reason:
                hit_obj["unreadable_reason"] = entry.unreadable_reason

            scored_hits.append((paper_score, hit_obj))

    scored_hits.sort(
        key=lambda pair: (-pair[0], pair[1]["domain_id"], pair[1]["source_id"])
    )
    final_hits = [pair[1] for pair in scored_hits[:eff_limit]]
    return {
        "query": q_raw,
        "total_matched_papers": len(scored_hits),
        "returned_papers": len(final_hits),
        "papers": final_hits,
    }
