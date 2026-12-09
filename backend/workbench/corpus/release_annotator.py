"""Derived verbatim verification annotator for published domain releases (EXTRACTION-SPEC §5.2, Task Item 6)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from workbench.governance.store import (
    list_domains,
    load_domain_parsed_docs,
    read_domain_meta,
    read_literature_manifest,
    read_release_bundle,
    utc_now_iso,
    write_evidence_annotations,
)
from workbench.meta_schema.models import LiteratureManifestEntry, QuoteKind
from workbench.meta_schema.structural_gate import iter_bundle_terms
from workbench.meta_schema.verbatim_matcher import (
    VerbatimAmbiguityError,
    is_coarse_or_empty_location,
    locate_quote_in_document,
)


def annotate_release_evidence(
    data_dir: Path,
    domain_id: str,
    version: str | None = None,
) -> dict[str, Any]:
    """Run deterministic verbatim check on a published release and write derived `evidence-annotations/<version>.json`."""
    meta = read_domain_meta(data_dir, domain_id)
    target_version = version or str(meta["head_version"])
    bundle = read_release_bundle(
        data_dir, domain_id, target_version, apply_annotations=False
    )
    manifest = read_literature_manifest(data_dir, domain_id)
    parsed_docs = load_domain_parsed_docs(data_dir, domain_id, manifest) or {}
    manifest_by_sid: dict[str, LiteratureManifestEntry] = (
        manifest.entry_by_source_id_map() if manifest is not None else {}
    )

    anchors_out: list[dict[str, Any]] = []
    total_anchors = 0
    s0_skeleton = 0
    non_s0_anchors = 0
    verbatim_count = 0
    summary_with_file_count = 0
    no_file_count = 0

    for kind, term in iter_bundle_terms(bundle):
        for idx, ev in enumerate(term.evidence):
            total_anchors += 1
            sid = ev.source_id.strip()
            reason = ev.modeling_reason or term.why_needed or ""

            if sid == "S0":
                s0_skeleton += 1
                anchors_out.append(
                    {
                        "term_code": term.code,
                        "term_kind": kind,
                        "anchor_index": idx,
                        "source_id": sid,
                        "location": ev.location,
                        "resolved_location": ev.location,
                        "quote": ev.quote,
                        "modeling_reason": reason,
                        "quote_kind": "source_summary",
                        "verification_status": "skeleton_s0",
                    }
                )
                continue

            non_s0_anchors += 1
            m_entry = manifest_by_sid.get(sid)
            doc = parsed_docs.get(sid)
            if doc is None and m_entry is not None:
                doc = parsed_docs.get(m_entry.source_id)

            if (
                m_entry is None
                or m_entry.inclusion_status != "included"
                or not m_entry.readable
                or doc is None
            ):
                no_file_count += 1
                anchors_out.append(
                    {
                        "term_code": term.code,
                        "term_kind": kind,
                        "anchor_index": idx,
                        "source_id": sid,
                        "location": ev.location,
                        "resolved_location": ev.location,
                        "quote": ev.quote,
                        "modeling_reason": reason,
                        "quote_kind": "source_summary",
                        "verification_status": "no_readable_file",
                    }
                )
                continue

            q_kind: QuoteKind = "source_summary"
            ver_status = "summary_not_verbatim"
            match_stage: str | None = None
            resolved_loc = ev.location

            try:
                hit = locate_quote_in_document(doc, ev.quote)
            except VerbatimAmbiguityError:
                hit = None
                ver_status = "ambiguous_formula_projection"

            if hit is not None:
                q_kind = "verbatim_quote"
                ver_status = "verbatim_matched"
                match_stage = hit.stage
                resolved_loc = (
                    hit.location
                    if is_coarse_or_empty_location(ev.location) and hit.location
                    else (ev.location or hit.location)
                )
                verbatim_count += 1
            else:
                summary_with_file_count += 1

            anchors_out.append(
                {
                    "term_code": term.code,
                    "term_kind": kind,
                    "anchor_index": idx,
                    "source_id": sid,
                    "location": ev.location,
                    "resolved_location": resolved_loc,
                    "quote": ev.quote,
                    "modeling_reason": reason,
                    "quote_kind": q_kind,
                    "verification_status": ver_status,
                    "match_stage": match_stage,
                }
            )

    payload = {
        "domain_id": domain_id,
        "version": target_version,
        "annotated_at": utc_now_iso(),
        "summary": {
            "total_anchors": total_anchors,
            "s0_skeleton": s0_skeleton,
            "non_s0_anchors": non_s0_anchors,
            "has_readable_file_anchors": verbatim_count + summary_with_file_count,
            "verbatim_quote": verbatim_count,
            "source_summary": s0_skeleton + summary_with_file_count + no_file_count,
            "source_summary_with_file": summary_with_file_count,
            "no_readable_file": no_file_count,
        },
        "anchors": anchors_out,
    }
    write_evidence_annotations(data_dir, domain_id, target_version, payload)
    return payload


def annotate_all_published_releases(
    data_dir: Path,
    domains: tuple[str, ...] | None = None,
) -> dict[str, dict[str, Any]]:
    """Run derived verbatim annotation across all requested (or registered) domains' HEAD releases."""
    target_domains = (
        domains
        if domains is not None
        else tuple(str(d["id"]) for d in list_domains(data_dir))
    )
    out: dict[str, dict[str, Any]] = {}
    for did in target_domains:
        out[did] = annotate_release_evidence(data_dir, did)
    return out
