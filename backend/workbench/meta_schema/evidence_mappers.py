"""Deterministic mappers from the 4 legacy/skill evidence formats into unified EvidenceAnchor (EXTRACTION-SPEC §4.2, §4.3)."""

from __future__ import annotations

from typing import Any

from workbench.meta_schema.models import (
    EvidenceAnchor,
    LiteratureAlignmentManifest,
    OntologyBundle,
    QuoteKind,
    SourceRecord,
)
from workbench.meta_schema.verbatim_matcher import (
    ParsedDocument,
    VerbatimAmbiguityError,
    is_coarse_or_empty_location,
    locate_quote_in_document,
    normalize_doi_string,
    resolve_source_id_deterministic,
)


def _refine_anchor_against_parsed_docs(
    anchor: EvidenceAnchor,
    parsed_docs: dict[str, ParsedDocument] | None,
) -> tuple[EvidenceAnchor, bool]:
    """Attempt verbatim match in `parsed_docs[anchor.source_id]` and backfill/refine `location` (§4.3)."""
    if not parsed_docs or not anchor.source_id or anchor.source_id == "S0":
        return anchor, False
    doc = parsed_docs.get(anchor.source_id)
    if doc is None or not anchor.quote.strip():
        return anchor, False
    try:
        hit = locate_quote_in_document(doc, anchor.quote)
    except VerbatimAmbiguityError:
        return anchor, False
    if hit is None:
        return anchor, False

    new_loc = anchor.location
    if is_coarse_or_empty_location(new_loc):
        new_loc = hit.location
    return (
        anchor.model_copy(
            update={
                "quote": hit.matched_quote,
                "location": new_loc,
                "quote_kind": "verbatim_quote",
            }
        ),
        True,
    )


# ---------------------------------------------------------------------------
# ① `domain-ontology-design` machine output: `evidence[{code, quote, modeling_reason}]`
# ---------------------------------------------------------------------------


def map_design_skill_evidence(
    raw_evidence: list[dict[str, Any]],
    *,
    slot_source_id: str | None = None,
    manifest: LiteratureAlignmentManifest | None = None,
    parsed_docs: dict[str, ParsedDocument] | None = None,
    locked_source_ids: set[str] | None = None,
) -> dict[str, list[EvidenceAnchor]]:
    """Map Format ① (`domain-ontology-design` output) to unified EvidenceAnchor lists grouped by `code`."""
    by_code: dict[str, list[EvidenceAnchor]] = {}
    for row in raw_evidence:
        if not isinstance(row, dict):
            continue
        code = str(row.get("code") or "").strip()
        quote = str(row.get("quote") or "").strip()
        if not code:
            continue
        reason = str(row.get("modeling_reason") or row.get("role") or "").strip()
        resolved_sid = resolve_source_id_deterministic(
            manifest=manifest,
            parsed_docs=parsed_docs,
            slot_source_id=str(row.get("source_id") or "").strip() or slot_source_id,
            doi=row.get("doi"),
            pmcid=row.get("pmcid"),
            local_file=row.get("local_file"),
            quote=quote,
            locked_source_ids=locked_source_ids,
        )
        anchor = EvidenceAnchor(
            source_id=resolved_sid or "",
            location=str(row.get("location") or "").strip(),
            quote=quote,
            modeling_reason=reason,
            quote_kind="verbatim_quote",
            doi=normalize_doi_string(row.get("doi")) or row.get("doi"),
        )
        anchor, _ = _refine_anchor_against_parsed_docs(anchor, parsed_docs)
        by_code.setdefault(code, []).append(anchor)
    return by_code


# ---------------------------------------------------------------------------
# ② `domain-ontology-studio` `modeling-notes.json`
# ---------------------------------------------------------------------------


def map_modeling_notes_evidence(
    notes: dict[str, Any],
    *,
    manifest: LiteratureAlignmentManifest | None = None,
    parsed_docs: dict[str, ParsedDocument] | None = None,
) -> tuple[list[SourceRecord], dict[str, list[EvidenceAnchor]], dict[str, dict[str, str]]]:
    """Map Format ② (`modeling-notes.json`) into `(SourceRecord[], anchors_by_code, term_meta_by_code)`."""
    raw_sources = notes.get("sources") if isinstance(notes.get("sources"), list) else []
    source_records: list[SourceRecord] = []
    local_to_domain_sid: dict[str, str] = {}
    doi_by_sid: dict[str, str | None] = {}

    for raw_src in raw_sources:
        if not isinstance(raw_src, dict) or not str(raw_src.get("id") or "").strip():
            continue
        local_id = str(raw_src["id"]).strip()
        norm_doi = normalize_doi_string(raw_src.get("doi")) or raw_src.get("doi")
        aligned_sid = resolve_source_id_deterministic(
            manifest=manifest,
            parsed_docs=parsed_docs,
            doi=raw_src.get("doi"),
            pmcid=raw_src.get("pmcid"),
            code_number=raw_src.get("code_number"),
            local_file=raw_src.get("local_file") or raw_src.get("name"),
        )
        effective_id = aligned_sid or local_id
        local_to_domain_sid[local_id] = effective_id
        doi_by_sid[effective_id] = norm_doi
        source_records.append(
            SourceRecord(
                id=effective_id,
                name=str(raw_src.get("name") or effective_id),
                kind=str(raw_src.get("kind") or "research_article"),
                doi=norm_doi,
                url=raw_src.get("url"),
                local_file=raw_src.get("local_file"),
                reading_status=str(raw_src.get("reading_status") or ""),
            )
        )

    anchors_by_code: dict[str, list[EvidenceAnchor]] = {}
    term_meta_by_code: dict[str, dict[str, str]] = {}
    terms_dict = notes.get("terms") if isinstance(notes.get("terms"), dict) else {}

    for code, term_info in terms_dict.items():
        if not isinstance(term_info, dict):
            continue
        reason = str(term_info.get("reason") or "").strip()
        status = str(term_info.get("status") or "").strip()
        source_kind = str(term_info.get("source_kind") or "").strip()
        term_meta_by_code[str(code)] = {
            "reason": reason,
            "status": status,
            "source_kind": source_kind,
        }
        ev_list = term_info.get("evidence") if isinstance(term_info.get("evidence"), list) else []
        mapped_list: list[EvidenceAnchor] = []
        for ev in ev_list:
            if not isinstance(ev, dict):
                continue
            raw_sid = str(ev.get("source_id") or "").strip()
            sid = local_to_domain_sid.get(raw_sid, raw_sid)
            q_kind: QuoteKind = "source_summary" if sid == "S0" else "verbatim_quote"
            anchor = EvidenceAnchor(
                source_id=sid,
                location=str(ev.get("location") or "").strip(),
                quote=str(ev.get("quote") or "").strip(),
                modeling_reason=str(ev.get("modeling_reason") or ev.get("role") or reason),
                quote_kind=q_kind,
                doi=ev.get("doi") or doi_by_sid.get(sid),
            )
            anchor, _ = _refine_anchor_against_parsed_docs(anchor, parsed_docs)
            mapped_list.append(anchor)
        anchors_by_code[str(code)] = mapped_list

    return source_records, anchors_by_code, term_meta_by_code


# ---------------------------------------------------------------------------
# ③ Published 3-domain `bundle.json`
# ---------------------------------------------------------------------------


def map_published_bundle_evidence(
    term_why_needed: str,
    raw_evidence: list[dict[str, Any] | EvidenceAnchor],
    *,
    default_quote_kind: QuoteKind = "verbatim_quote",
    parsed_docs: dict[str, ParsedDocument] | None = None,
) -> list[EvidenceAnchor]:
    """Map Format ③ (published `bundle.json` term evidence) to unified EvidenceAnchor (§4.2 ③)."""
    out: list[EvidenceAnchor] = []

    for item in raw_evidence:
        ev_dict = item.model_dump() if isinstance(item, EvidenceAnchor) else dict(item)
        sid = str(ev_dict.get("source_id") or "").strip()
        quote = str(ev_dict.get("quote") or "").strip()
        loc = str(ev_dict.get("location") or "").strip()
        reason = str(
            ev_dict.get("modeling_reason") or ev_dict.get("role") or term_why_needed or ""
        ).strip()

        if sid == "S0":
            out.append(
                EvidenceAnchor(
                    source_id=sid,
                    location=loc,
                    quote=quote,
                    modeling_reason=reason,
                    quote_kind="source_summary",
                    doi=ev_dict.get("doi"),
                )
            )
            continue

        initial_kind: QuoteKind = (
            "source_summary"
            if ev_dict.get("quote_kind") == "source_summary"
            else default_quote_kind
        )
        anchor = EvidenceAnchor(
            source_id=sid,
            location=loc,
            quote=quote,
            modeling_reason=reason,
            quote_kind=initial_kind,
            doi=ev_dict.get("doi"),
        )
        if parsed_docs is not None:
            refined, matched = _refine_anchor_against_parsed_docs(anchor, parsed_docs)
            if matched:
                anchor = refined
            else:
                anchor = anchor.model_copy(update={"quote_kind": "source_summary"})
        out.append(anchor)
    return out


# ---------------------------------------------------------------------------
# ④ Corpus 04/05 TSV (`领域实体_角色与原句复核.tsv`) & JSON (`正式论文证据索引.json`)
# ---------------------------------------------------------------------------


def map_corpus_tsv_evidence(
    tsv_text: str,
    *,
    manifest: LiteratureAlignmentManifest | None = None,
    parsed_docs: dict[str, ParsedDocument] | None = None,
    name_to_code: dict[str, str] | None = None,
) -> dict[str, list[EvidenceAnchor]]:
    """Map Format ④-A (6-column TSV `领域实体_角色与原句复核.tsv`) to EvidenceAnchor lists keyed by term name or code."""
    lines = [ln for ln in tsv_text.splitlines() if ln.strip()]
    if not lines:
        return {}

    start_idx = 0
    first_cols = lines[0].split("\t")
    if first_cols and ("实体" in first_cols[0] or "定位" in lines[0] or "连续原文" in lines[0]):
        start_idx = 1

    grouped: dict[str, list[EvidenceAnchor]] = {}
    for ln in lines[start_idx:]:
        cols = ln.split("\t")
        if len(cols) < 6:
            continue
        term_label = cols[0].strip()
        _basis_kind = cols[1].strip()
        formal_source = cols[2].strip()
        location = cols[3].strip()
        quote = cols[4].strip()
        modeling_reason = cols[5].strip()

        key = (name_to_code or {}).get(term_label, term_label)
        norm_doi = normalize_doi_string(formal_source)
        resolved_sid = resolve_source_id_deterministic(
            manifest=manifest,
            parsed_docs=parsed_docs,
            doi=norm_doi,
            code_number=None if norm_doi else formal_source,
            local_file=None if norm_doi else formal_source,
            quote=quote,
        )
        anchor = EvidenceAnchor(
            source_id=resolved_sid or formal_source,
            location=location,
            quote=quote,
            modeling_reason=modeling_reason,
            quote_kind="verbatim_quote",
            doi=norm_doi,
        )
        anchor, _ = _refine_anchor_against_parsed_docs(anchor, parsed_docs)
        grouped.setdefault(key, []).append(anchor)

    return grouped


def map_corpus_index_json_evidence(
    index_data: dict[str, Any],
    *,
    manifest: LiteratureAlignmentManifest | None = None,
    parsed_docs: dict[str, ParsedDocument] | None = None,
    name_to_code: dict[str, str] | None = None,
) -> dict[str, list[EvidenceAnchor]]:
    """Map Format ④-B (`正式论文证据索引.json` `articles[].evidence[]`) to unified EvidenceAnchors."""
    articles = index_data.get("articles") if isinstance(index_data.get("articles"), list) else []
    grouped: dict[str, list[EvidenceAnchor]] = {}

    for art in articles:
        if not isinstance(art, dict):
            continue
        raw_doi = art.get("doi")
        norm_doi = normalize_doi_string(raw_doi)
        pmcid = art.get("pmcid")
        local_file = art.get("local_file")
        resolved_sid = resolve_source_id_deterministic(
            manifest=manifest,
            parsed_docs=parsed_docs,
            doi=norm_doi,
            pmcid=pmcid,
            local_file=local_file,
        )
        sid = resolved_sid or str(norm_doi or local_file or "")
        ev_items = art.get("evidence") if isinstance(art.get("evidence"), list) else []
        for ev in ev_items:
            if not isinstance(ev, dict):
                continue
            term_label = str(ev.get("term") or "").strip()
            key = (name_to_code or {}).get(term_label, term_label or sid)
            section = str(ev.get("section") or "").strip()
            boundary = str(ev.get("boundary") or "").strip()

            for q_field in ("quote", "result_quote"):
                q_val = str(ev.get(q_field) or "").strip()
                if not q_val:
                    continue
                anchor = EvidenceAnchor(
                    source_id=sid,
                    location=section,
                    quote=q_val,
                    modeling_reason=boundary,
                    quote_kind="verbatim_quote",
                    doi=norm_doi,
                )
                anchor, _ = _refine_anchor_against_parsed_docs(anchor, parsed_docs)
                grouped.setdefault(key, []).append(anchor)

    return grouped


def apply_evidence_annotations_to_bundle(
    bundle: OntologyBundle,
    annotations: dict[str, Any] | None,
) -> OntologyBundle:
    """Overlay derived `quote_kind` / `modeling_reason` annotations onto a loaded release bundle without altering release files."""
    by_key: dict[tuple[str, str, str], dict[str, Any]] = {}
    if annotations and isinstance(annotations.get("anchors"), list):
        for row in annotations["anchors"]:
            if isinstance(row, dict) and row.get("term_code"):
                k = (
                    str(row["term_code"]),
                    str(row.get("source_id") or ""),
                    str(row.get("quote") or ""),
                )
                by_key[k] = row

    copied = bundle.model_copy(deep=True)
    for collection in (
        copied.entity_types,
        copied.relation_types,
        copied.properties,
        copied.parameter_catalog,
    ):
        for term in collection:
            new_evs: list[EvidenceAnchor] = []
            for ev in term.evidence:
                ann = by_key.get((term.code, ev.source_id, ev.quote))
                reason = (
                    ev.modeling_reason
                    or (str(ann.get("modeling_reason") or "") if ann is not None else "")
                    or term.why_needed
                    or ""
                )
                if ann is not None:
                    q_kind: QuoteKind = (
                        "verbatim_quote"
                        if ann.get("quote_kind") == "verbatim_quote"
                        else "source_summary"
                    )
                    loc = str(ann.get("resolved_location") or ev.location)
                elif ev.source_id == "S0":
                    q_kind = "source_summary"
                    loc = ev.location
                else:
                    q_kind = ev.quote_kind
                    loc = ev.location
                new_evs.append(
                    ev.model_copy(
                        update={
                            "modeling_reason": reason,
                            "quote_kind": q_kind,
                            "location": loc,
                        }
                    )
                )
            term.evidence = new_evs
    return copied
