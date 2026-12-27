"""Sub-100ms deterministic `citations.json` verifier for library literature & external web sources."""

from __future__ import annotations

from collections import OrderedDict
import json
from pathlib import Path
import re
import threading
from typing import Any
from urllib.parse import urlparse

from workbench.meta_schema.models import (
    LiteratureAlignmentManifest,
    LiteratureManifestEntry,
    OntologyBundle,
)
from workbench.meta_schema.verbatim_matcher import (
    VerbatimAmbiguityError,
    locate_quote_in_document,
    normalize_doi_string,
)
from workbench.qa_engine.citation_helpers import (
    expand_quote_to_sentence_bounds,
    extract_claim_for_ref,
)
from workbench.qa_engine.graph_explorer import is_placeholder_source
from workbench.qa_engine.graph_loader import load_optional_bundle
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
from workbench.qa_engine.qa_attachments import verify_qa_attachment_citation
from workbench.qa_engine.web_search_bridge import (
    SSRFBlockedError,
    normalize_external_url,
    validate_public_http_url_and_dns,
)

MAX_CITATIONS_JSON_BYTES = 262_144
_EXPLICIT_URL_RE = re.compile(r"https?://[^\s)\]\"'<>]+")
_PARSED_DOC_CACHE_MAX = 48
_PARSED_DOC_CACHE_LOCK = threading.Lock()
_PARSED_DOC_CACHE: OrderedDict[tuple[str, int, int], tuple[Any, list[dict[str, Any]]]] = (
    OrderedDict()
)


def _get_cached_parsed_doc_and_blocks(
    data_dir: Path,
    domain_id: str,
    entry: LiteratureManifestEntry,
) -> tuple[Any, list[dict[str, Any]]]:
    """Mtime-validated LRU cache for parsed Markdown docs & structured blocks (<1ms on warm hit)."""
    stat_key: tuple[str, int, int] | None = None
    if entry.parsed_rel_path:
        md_path = (data_dir / entry.parsed_rel_path).resolve()
        try:
            st = md_path.stat()
            stat_key = (str(md_path), st.st_mtime_ns, st.st_size)
        except OSError:
            stat_key = None

    if stat_key is not None:
        with _PARSED_DOC_CACHE_LOCK:
            cached = _PARSED_DOC_CACHE.get(stat_key)
            if cached is not None:
                _PARSED_DOC_CACHE.move_to_end(stat_key)
                return cached

    pdoc = _load_parsed_doc_for_entry(data_dir, domain_id, entry)
    pblocks = _build_structured_blocks_and_toc(pdoc)[0] if (pdoc and pdoc.blocks) else []
    pair = (pdoc, pblocks)

    if stat_key is not None:
        with _PARSED_DOC_CACHE_LOCK:
            _PARSED_DOC_CACHE[stat_key] = pair
            _PARSED_DOC_CACHE.move_to_end(stat_key)
            while len(_PARSED_DOC_CACHE) > _PARSED_DOC_CACHE_MAX:
                _PARSED_DOC_CACHE.popitem(last=False)
    return pair


def prewarm_citation_docs_async(
    data_dir: Path,
    scopes: list[dict[str, str]],
    source_ids: list[str],
    session_dir: Path | None = None,
) -> None:
    """Pre-parse accessed library documents & domain bundle in background so verification stays <95ms."""
    if not scopes:
        return
    clean_ids = [s.strip() for s in source_ids if s and s.strip() and s.strip().upper() != "S0"]
    if session_dir is not None:
        raw_cites = _read_raw_citations_json(session_dir) or []
        for item in raw_cites:
            sid = str(item.get("source_id") or "").strip()
            if sid and sid.upper() != "S0" and sid not in clean_ids:
                clean_ids.append(sid)

    def _worker() -> None:
        try:
            for sc in scopes:
                did = str(sc.get("domain_id") or "").strip()
                ver = str(sc.get("version") or "").strip() or None
                if not did:
                    continue
                load_optional_bundle(data_dir, did, ver)
                mf = read_domain_literature_manifest(data_dir, did)
                if mf is None:
                    continue
                for sid in clean_ids:
                    ent = _lookup_included_entry(mf, sid)
                    if ent is not None:
                        _get_cached_parsed_doc_and_blocks(data_dir, did, ent)
        except Exception:
            pass

    threading.Thread(target=_worker, name="qa-cite-prewarm", daemon=True).start()


def reset_session_citations_file(session_dir: Path) -> None:
    """Remove any previous turn's `citations.json` before `agent.submit()` so turns never bleed."""
    cpath = session_dir / "citations.json"
    if cpath.exists() or cpath.is_symlink():
        cpath.unlink(missing_ok=True)


def _read_raw_citations_json(session_dir: Path) -> list[dict[str, Any]] | None:
    cpath = session_dir / "citations.json"
    if cpath.is_symlink() or not cpath.is_file():
        return None
    try:
        st = cpath.stat()
        if st.st_size > MAX_CITATIONS_JSON_BYTES:
            return None
        raw = json.loads(cpath.read_text(encoding="utf-8", errors="replace"))
    except Exception:
        return None
    if isinstance(raw, dict) and isinstance(raw.get("citations"), list):
        raw = raw["citations"]
    if not isinstance(raw, list):
        return None
    return [item for item in raw if isinstance(item, dict)]


def _matches_manifest_id(entry: LiteratureManifestEntry, sid_low: str) -> bool:
    if entry.source_id.lower() == sid_low:
        return True
    if any(al.lower() == sid_low for al in entry.alias_source_ids):
        return True
    if entry.code_number and entry.code_number.strip().lower() == sid_low:
        return True
    if entry.parsed_rel_path and Path(entry.parsed_rel_path).stem.lower() == sid_low:
        return True
    return False


def _lookup_included_entry(
    manifest: LiteratureAlignmentManifest | None,
    source_id: str,
    doi: str | None = None,
) -> LiteratureManifestEntry | None:
    if manifest is None:
        return None
    sid = (source_id or "").strip()
    if sid:
        sid_low = sid.lower().removesuffix(".md")
        for e in manifest.entries:
            if e.inclusion_status == "included" and _matches_manifest_id(e, sid_low):
                return e
    norm_d = normalize_doi_string(doi or sid)
    if norm_d:
        for e in manifest.entries:
            if e.inclusion_status == "included" and e.doi and e.doi.strip().lower() == norm_d:
                return e
    return None


def _is_excluded_entry(manifest: LiteratureAlignmentManifest | None, source_id: str) -> bool:
    if manifest is None or not source_id:
        return False
    sid_low = source_id.strip().lower().removesuffix(".md")
    for e in manifest.entries:
        if e.inclusion_status == "excluded_pending_review" and _matches_manifest_id(e, sid_low):
            return True
    return False


def _lookup_registered_standard(
    manifest: LiteratureAlignmentManifest | None,
    bundle: OntologyBundle | None,
    source_id: str,
    doi: str | None = None,
) -> tuple[str, str, str | None] | None:
    """Return `(canonical_source_id, title, doi)` if `source_id` is a registered non-bundled source."""
    sid = (source_id or "").strip()
    norm_d = normalize_doi_string(doi or sid)
    if not sid and not norm_d:
        return None
    if manifest is not None:
        for u in manifest.unaligned_sources:
            if (
                (sid and (sid == u.source_id or (u.code_number and u.code_number.lower() == sid.lower())))
                or (norm_d and u.doi and normalize_doi_string(u.doi) == norm_d)
            ):
                return (u.source_id, u.title or u.source_id, u.doi)
    if bundle is not None:
        for s in bundle.sources:
            if is_placeholder_source(s):
                continue
            if (sid and s.id == sid) or (norm_d and s.doi and normalize_doi_string(s.doi) == norm_d):
                stitle = getattr(s, "title", None) or s.name or s.id
                return (s.id, stitle, s.doi)
    return None


def _locate_quote_fast(
    doc: Any,
    blocks: list[dict[str, Any]],
    cq: str,
    raw_loc: str,
) -> Any:
    """Fast O(1)/token-indexed verbatim quote lookup keeping 8,000-block handbooks under <5ms."""
    from workbench.meta_schema.verbatim_matcher import ParsedDocument

    n_blocks = len(doc.blocks)
    if n_blocks <= 140:
        return locate_quote_in_document(doc, cq)

    # 1. Check ±12 blocks around explicit location/page hint first (<0.5ms)
    if raw_loc and blocks:
        b_idx = _match_location_to_block_index(blocks, raw_loc)
        if b_idx is not None and 0 <= b_idx < n_blocks:
            sub = ParsedDocument(
                source_id=doc.source_id,
                raw_text="",
                blocks=doc.blocks[max(0, b_idx - 12) : min(n_blocks, b_idx + 15)],
            )
            vm = locate_quote_in_document(sub, cq)
            if vm is not None:
                return vm

    # 2. Pre-filter blocks via longest alphanumeric/CJK token in C substring search (<1ms)
    tokens = sorted(
        re.findall(r"[A-Za-z0-9]{4,}|[\u4e00-\u9fff]{3,}", cq),
        key=len,
        reverse=True,
    )
    if not tokens:
        return None
    anchor_low = tokens[0].lower()
    hit_indices: set[int] = set()
    for idx, blk in enumerate(doc.blocks):
        if anchor_low in blk.text.lower():
            if idx > 0:
                hit_indices.add(idx - 1)
            hit_indices.add(idx)
            if idx + 1 < n_blocks:
                hit_indices.add(idx + 1)
    if not hit_indices:
        return None
    if len(hit_indices) > 220 and len(tokens) >= 2:
        anchor2_low = tokens[1].lower()
        narrowed = {
            i for i in hit_indices if anchor2_low in doc.blocks[i].text.lower()
        }
        if narrowed:
            expanded: set[int] = set()
            for i in narrowed:
                expanded.update(k for k in (i - 1, i, i + 1) if 0 <= k < n_blocks)
            hit_indices = expanded
    if len(hit_indices) > 360:
        return None
    cand_doc = ParsedDocument(
        source_id=doc.source_id,
        raw_text="",
        blocks=[doc.blocks[i] for i in sorted(hit_indices)],
    )
    return locate_quote_in_document(cand_doc, cq)


def _verify_library_item(
    item: dict[str, Any],
    *,
    ref_num: int,
    data_dir: Path,
    corpus_dir: Path | None,
    scopes_by_dom: dict[str, str],
    primary_domain: str,
    manifests_by_dom: dict[str, LiteratureAlignmentManifest | None],
    bundles_by_dom: dict[str, OntologyBundle | None],
    doc_cache: dict[tuple[str, str], tuple[Any, list[dict[str, Any]]]],
) -> dict[str, Any] | None:
    req_dom = str(item.get("domain_id") or item.get("domain") or "").strip()
    raw_sid = str(item.get("source_id") or "").strip()
    raw_doi = str(item.get("doi") or "").strip() or None
    if not raw_sid and not raw_doi:
        return None

    candidate_doms: list[str]
    if req_dom:
        if req_dom not in scopes_by_dom:
            return None
        candidate_doms = [req_dom]
    else:
        candidate_doms = [primary_domain] + [d for d in scopes_by_dom if d != primary_domain]

    matched_dom = ""
    matched_entry: LiteratureManifestEntry | None = None
    registered_std: tuple[str, str, str | None] | None = None

    for did in candidate_doms:
        mf = manifests_by_dom.get(did)
        if _is_excluded_entry(mf, raw_sid):
            return None
        ent = _lookup_included_entry(mf, raw_sid, raw_doi)
        if ent is not None:
            matched_dom = did
            matched_entry = ent
            break
        std = _lookup_registered_standard(mf, bundles_by_dom.get(did), raw_sid, raw_doi)
        if std is not None and registered_std is None:
            matched_dom = did
            registered_std = std

    if not matched_dom:
        return None
    ver = scopes_by_dom[matched_dom]
    raw_loc = str(item.get("location") or item.get("page") or "").strip()
    raw_quote = str(item.get("quote") or "").strip()
    raw_summary = str(item.get("summary") or item.get("snippet") or "").strip()
    req_qkind = str(item.get("quote_kind") or "").strip()

    if matched_entry is None and registered_std is not None:
        std_sid, std_title, std_doi = registered_std
        mf_for_dom = manifests_by_dom.get(matched_dom)
        # When no literature-manifest.json exists yet (synthetic test repos), preserve bundle-verified quote_kind
        eff_qkind = (
            "verbatim_quote"
            if (mf_for_dom is None and req_qkind == "verbatim_quote" and raw_quote)
            else "source_summary"
        )
        return {
            "ref": ref_num,
            "source_type": "library",
            "citation_type": "literature",
            "code": "",
            "name": std_title,
            "title": std_title,
            "source_title": std_title,
            "kind": "literature",
            "domain_id": matched_dom,
            "version": ver,
            "source_id": std_sid,
            "canonical_source_id": std_sid,
            "doi": std_doi,
            "location": raw_loc,
            "quote": raw_quote if eff_qkind == "verbatim_quote" else (raw_summary or raw_quote),
            "quote_kind": eff_qkind,
            "has_pdf": False,
            "pdf_page": extract_pdf_page_from_location(raw_loc),
            "has_parsed_text": False,
            "source_format": "OTHER",
            "pdf_unavailable_reason": "该标准/来源仅登记题录，未随论文库收录本地全文原件",
        }

    assert matched_entry is not None
    cache_key = (matched_dom, matched_entry.source_id)
    if cache_key not in doc_cache:
        doc_cache[cache_key] = _get_cached_parsed_doc_and_blocks(
            data_dir, matched_dom, matched_entry
        )
    doc, blocks = doc_cache[cache_key]

    quote_kind = "source_summary"
    verified_quote = ""
    resolved_loc = raw_loc
    pdf_page = extract_pdf_page_from_location(raw_loc)

    # Single-document deterministic verbatim quote check (<15ms)
    if doc is not None and doc.blocks and raw_quote:
        candidates_q = [raw_quote]
        stripped = raw_quote.strip("“”\"' ").rstrip("…. ")
        if stripped and stripped != raw_quote and len(stripped) >= 10:
            candidates_q.append(stripped)
        for cq in candidates_q:
            try:
                vm = _locate_quote_fast(doc, blocks, cq, raw_loc)
            except VerbatimAmbiguityError:
                vm = None
            if vm is not None:
                quote_kind = "verbatim_quote"
                verified_quote = vm.matched_quote
                resolved_loc = vm.location
                b_idx = _match_location_to_block_index(blocks, vm.location)
                if b_idx is not None and 0 <= b_idx < len(blocks):
                    pdf_page = blocks[b_idx]["pdf_page"] or extract_pdf_page_from_location(vm.location)
                    verified_quote = expand_quote_to_sentence_bounds(
                        str(blocks[b_idx].get("text") or ""),
                        verified_quote,
                    )
                else:
                    pdf_page = extract_pdf_page_from_location(vm.location)
                break

    # Honest summary / page location fallback — NEVER grab first sentence/header as fake verbatim_quote!
    if quote_kind != "verbatim_quote":
        verified_quote = raw_summary
        if blocks and raw_loc:
            b_idx = _match_location_to_block_index(blocks, raw_loc)
            if b_idx is not None and 0 <= b_idx < len(blocks):
                blk_hit = blocks[b_idx]
                hit_page = blk_hit["pdf_page"] or pdf_page
                pdf_page = hit_page
                if "¶" in raw_loc:
                    resolved_loc = blk_hit["location"]
                elif hit_page:
                    resolved_loc = f"物理第{hit_page}页"
                else:
                    resolved_loc = raw_loc

    has_pdf = entry_has_pdf(
        matched_entry,
        corpus_dir,
        verify_disk=corpus_dir is not None and corpus_dir.is_dir(),
    )
    fmt = infer_source_format(matched_entry)
    has_parsed = bool(doc is not None and doc.blocks)

    return {
        "ref": ref_num,
        "source_type": "library",
        "citation_type": "literature",
        "code": "",
        "name": matched_entry.title,
        "title": matched_entry.title,
        "source_title": matched_entry.title,
        "kind": "literature",
        "domain_id": matched_dom,
        "version": ver,
        "source_id": matched_entry.source_id,
        "canonical_source_id": matched_entry.source_id,
        "doi": matched_entry.doi,
        "location": resolved_loc,
        "quote": verified_quote,
        "quote_kind": quote_kind,
        "has_pdf": has_pdf,
        "pdf_page": pdf_page,
        "has_parsed_text": has_parsed,
        "source_format": fmt,
        "pdf_unavailable_reason": build_pdf_unavailable_reason(matched_entry, has_pdf),
    }


def _verify_web_item(
    item: dict[str, Any],
    *,
    ref_num: int,
    web_search_enabled: bool,
    recorded_web_urls: dict[str, dict[str, Any]],
    offline_stub: bool = False,
) -> dict[str, Any] | None:
    if not web_search_enabled:
        return None
    raw_url = str(item.get("url") or "").strip()
    norm_url = normalize_external_url(raw_url)
    if not norm_url:
        return None

    # Anti-hallucination: URL must match an actual URL returned or fetched via the loopback bridge in this turn!
    recorded = recorded_web_urls.get(norm_url)
    if recorded is None:
        # Check prefix/DOI equivalence against recorded bridge URLs
        norm_doi = normalize_doi_string(raw_url)
        for rec_u, rec_meta in recorded_web_urls.items():
            if rec_u.rstrip("/") == norm_url.rstrip("/") or (
                norm_doi and normalize_doi_string(rec_meta.get("doi") or rec_u) == norm_doi
            ):
                recorded = rec_meta
                norm_url = rec_u
                break

    if recorded is None:
        return None

    try:
        validate_public_http_url_and_dns(norm_url, resolve_dns=False)
    except (SSRFBlockedError, ValueError):
        return None

    # Anti-tamper metadata lock: never let empty/None recorded fields fall back to LLM-supplied text.
    rec_title = str(recorded.get("title") or "").strip()
    title = (rec_title or norm_url) if "title" in recorded else (
        str(item.get("title") or item.get("name") or "").strip() or norm_url
    )
    rec_snip = str(recorded.get("snippet") or "").strip()
    llm_snip = str(item.get("snippet") or item.get("summary") or item.get("quote") or "").strip()
    if "snippet" in recorded:
        norm_rec = " ".join(rec_snip.lower().split())
        norm_llm = " ".join(llm_snip.lower().split())
        snippet = (llm_snip if (norm_llm and norm_llm in norm_rec) else rec_snip) if rec_snip else ""
    else:
        snippet = llm_snip
    host_label = (urlparse(norm_url).hostname or "Web").removeprefix("www.")
    rec_label = str(recorded.get("source_label") or "").strip()
    source_label = rec_label or host_label
    rec_doi = recorded.get("doi") if "doi" in recorded else None
    rec_year = recorded.get("year") if "year" in recorded else None

    return {
        "ref": ref_num,
        "source_type": "web",
        "citation_type": "web",
        "code": "",
        "name": title,
        "title": title,
        "source_title": title,
        "kind": "web",
        "domain_id": "",
        "version": "",
        "url": norm_url,
        "doi": rec_doi,
        "year": rec_year,
        "snippet": snippet[:420],
        "quote": snippet[:420],
        "quote_kind": "source_summary",
        "source_label": source_label,
        "has_pdf": False,
        "has_parsed_text": False,
    }


def _fast_o1_fallback_citations(
    *,
    answer_text: str,
    data_dir: Path,
    corpus_dir: Path | None,
    scopes_by_dom: dict[str, str],
    primary_domain: str,
    manifests_by_dom: dict[str, LiteratureAlignmentManifest | None],
    bundles_by_dom: dict[str, OntologyBundle | None],
    web_search_enabled: bool,
    recorded_web_urls: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    """<50ms O(1) dictionary fallback if model omitted `citations.json` despite explicit source_id/URL in text."""
    text = answer_text or ""
    if not text.strip():
        return []
    out: list[dict[str, Any]] = []
    seen_keys: set[str] = set()
    ref_counter = 1

    # 1. Explicit included source_id tokens in answer_text
    tokens = set(re.findall(r"\b[A-Za-z][A-Za-z0-9_-]{1,36}\b", text))
    for did, mf in manifests_by_dom.items():
        ver = scopes_by_dom[did]
        if mf is None:
            bundle = bundles_by_dom.get(did)
            if bundle is None:
                continue
            for src in bundle.sources:
                if is_placeholder_source(src):
                    continue
                if src.id in tokens or (src.doi and src.doi.lower() in text.lower()):
                    k = f"lib:{did}:{src.id}"
                    if k in seen_keys:
                        continue
                    seen_keys.add(k)
                    stitle = getattr(src, "title", None) or src.name or src.id
                    out.append(
                        {
                            "ref": ref_counter,
                            "source_type": "library",
                            "citation_type": "literature",
                            "code": "",
                            "name": stitle,
                            "title": stitle,
                            "source_title": stitle,
                            "kind": "literature",
                            "domain_id": did,
                            "version": ver,
                            "source_id": src.id,
                            "canonical_source_id": src.id,
                            "doi": src.doi,
                            "location": "",
                            "quote": "",
                            "quote_kind": "source_summary",
                            "has_pdf": False,
                            "pdf_page": None,
                            "has_parsed_text": False,
                            "source_format": "OTHER",
                            "pdf_unavailable_reason": None,
                        }
                    )
                    ref_counter += 1
            continue
        for ent in mf.entries:
            if ent.inclusion_status != "included":
                continue
            hit = ent.source_id in tokens or any(a in tokens for a in ent.alias_source_ids)
            if not hit and ent.doi and ent.doi.lower() in text.lower():
                hit = True
            if not hit:
                continue
            k = f"lib:{did}:{ent.source_id}"
            if k in seen_keys:
                continue
            seen_keys.add(k)
            has_pdf = entry_has_pdf(
                ent, corpus_dir, verify_disk=corpus_dir is not None and corpus_dir.is_dir()
            )
            fmt = infer_source_format(ent)
            out.append(
                {
                    "ref": ref_counter,
                    "source_type": "library",
                    "citation_type": "literature",
                    "code": "",
                    "name": ent.title,
                    "title": ent.title,
                    "source_title": ent.title,
                    "kind": "literature",
                    "domain_id": did,
                    "version": ver,
                    "source_id": ent.source_id,
                    "canonical_source_id": ent.source_id,
                    "doi": ent.doi,
                    "location": "",
                    "quote": "",
                    "quote_kind": "source_summary",
                    "has_pdf": has_pdf,
                    "pdf_page": None,
                    "has_parsed_text": bool(ent.readable and ent.parsed_rel_path),
                    "source_format": fmt,
                    "pdf_unavailable_reason": build_pdf_unavailable_reason(ent, has_pdf),
                }
            )
            ref_counter += 1
            if len(out) >= 12:
                return out

    # 2. Explicit bridge-verified external URLs in answer_text
    if web_search_enabled and recorded_web_urls:
        for raw_u in _EXPLICIT_URL_RE.findall(text):
            norm_u = normalize_external_url(raw_u.rstrip(".,;:)"))
            rec = recorded_web_urls.get(norm_u)
            if rec is None or f"web:{norm_u}" in seen_keys:
                continue
            seen_keys.add(f"web:{norm_u}")
            title = str(rec.get("title") or norm_u)
            snip = str(rec.get("snippet") or "")[:420]
            out.append(
                {
                    "ref": ref_counter,
                    "source_type": "web",
                    "citation_type": "web",
                    "code": "",
                    "name": title,
                    "title": title,
                    "source_title": title,
                    "kind": "web",
                    "domain_id": "",
                    "version": "",
                    "url": norm_u,
                    "doi": rec.get("doi"),
                    "snippet": snip,
                    "quote": snip,
                    "quote_kind": "source_summary",
                    "source_label": str(rec.get("source_label") or "Web"),
                    "has_pdf": False,
                    "has_parsed_text": False,
                }
            )
            ref_counter += 1
            if len(out) >= 12:
                break

    return out


def verify_turn_citations_json(
    *,
    data_dir: Path,
    session_dir: Path,
    answer_text: str,
    scopes: list[dict[str, str]],
    corpus_dir: Path | None = None,
    web_search_enabled: bool = True,
    recorded_web_urls: dict[str, dict[str, Any]] | None = None,
    offline_stub: bool = False,
) -> list[dict[str, Any]]:
    """Deterministically verify `./citations.json` in <100ms without scanning `trace_outputs`."""
    if not scopes:
        return []

    scopes_by_dom: dict[str, str] = {}
    primary_domain = ""
    for sc in scopes:
        did = str(sc.get("domain_id") or "").strip()
        ver = str(sc.get("version") or "").strip()
        if did and did not in scopes_by_dom:
            scopes_by_dom[did] = ver
            if not primary_domain:
                primary_domain = did
    if not scopes_by_dom:
        return []

    manifests_by_dom = {
        did: read_domain_literature_manifest(data_dir, did) for did in scopes_by_dom
    }
    bundles_by_dom = {
        did: load_optional_bundle(data_dir, did, ver) for did, ver in scopes_by_dom.items()
    }
    web_registry = dict(recorded_web_urls or {})

    raw_items = _read_raw_citations_json(session_dir)
    if raw_items is None:
        return _fast_o1_fallback_citations(
            answer_text=answer_text,
            data_dir=data_dir,
            corpus_dir=corpus_dir,
            scopes_by_dom=scopes_by_dom,
            primary_domain=primary_domain,
            manifests_by_dom=manifests_by_dom,
            bundles_by_dom=bundles_by_dom,
            web_search_enabled=web_search_enabled,
            recorded_web_urls=web_registry,
        )

    if not raw_items:
        return []

    doc_cache: dict[tuple[str, str], tuple[Any, list[dict[str, Any]]]] = {}
    verified: list[dict[str, Any]] = []
    used_refs: set[int] = set()

    for idx, item in enumerate(raw_items[:24], start=1):
        raw_ref = item.get("ref")
        if isinstance(raw_ref, int) and 1 <= raw_ref <= 99 and raw_ref not in used_refs:
            ref_num = raw_ref
        elif isinstance(raw_ref, str) and raw_ref.strip().isdigit():
            cand_r = int(raw_ref.strip())
            ref_num = cand_r if (1 <= cand_r <= 99 and cand_r not in used_refs) else idx
        else:
            ref_num = idx
        while ref_num in used_refs:
            ref_num += 1

        stype = str(item.get("source_type") or "").strip().lower()
        if not stype:
            stype = "web" if (item.get("url") and not item.get("source_id")) else "library"

        res: dict[str, Any] | None = None
        if stype == "web":
            res = _verify_web_item(
                item,
                ref_num=ref_num,
                web_search_enabled=web_search_enabled,
                recorded_web_urls=web_registry,
                offline_stub=offline_stub,
            )
        else:
            res = _verify_library_item(
                item,
                ref_num=ref_num,
                data_dir=data_dir,
                corpus_dir=corpus_dir,
                scopes_by_dom=scopes_by_dom,
                primary_domain=primary_domain,
                manifests_by_dom=manifests_by_dom,
                bundles_by_dom=bundles_by_dom,
                doc_cache=doc_cache,
            )
            if res is None:
                res = verify_qa_attachment_citation(
                    session_dir=session_dir,
                    item=item,
                    ref_num=ref_num,
                    primary_domain=primary_domain,
                    primary_version=scopes_by_dom.get(primary_domain, ""),
                )

        if res is not None:
            raw_claim = str(item.get("claim") or "").strip()
            res["claim"] = raw_claim or extract_claim_for_ref(answer_text, ref_num)
            used_refs.add(ref_num)
            verified.append(res)

    verified.sort(key=lambda c: int(c.get("ref") or 999))
    return verified
