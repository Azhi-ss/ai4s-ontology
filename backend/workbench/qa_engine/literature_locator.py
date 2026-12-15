"""Physical PDF page parsing, structured block/TOC indexing, and location matching helpers."""

from __future__ import annotations

import re
from typing import Any

from workbench.meta_schema.verbatim_matcher import ParsedBlock, ParsedDocument

_PHYSICAL_PAGE_RE = re.compile(
    r"物理(?:第)?\s*(\d+)\s*(?:[-–—~～]\s*\d+\s*)?页"
    r"|\[Page\s*(\d+)\]"
    r"|(?:^|\b)Pages?\s*(\d+)\b"
    r"|第\s*(\d+)\s*(?:[-–—~～]\s*\d+\s*)?页"
    r"|(?:\[|^|\b)pp?\.?\s*(\d+)\b",
    re.IGNORECASE,
)
_BARE_PAGE_LIST_RE = re.compile(
    r"^\s*\[?\s*(?:pp?\.?\s*)?(\d{1,4})(?:\s*(?:[;,，；/]|[-–—~～])\s*\d{1,4})*\s*\]?\s*$",
    re.IGNORECASE,
)
_PURE_PAGE_HEADING_RE = re.compile(r"^(?:物理第?\s*\d+\s*页|Page\s*\d+)$", re.IGNORECASE)
_PARA_SUFFIX_RE = re.compile(r"(?:^|\s)¶(\d+)\s*$")
_PARA_SPEC_RANGE_RE = re.compile(r"^¶?\s*(\d+)\s*(?:[-–~～:..]+\s*¶?\s*(\d+))?$")
_PAGE_SPEC_RANGE_RE = re.compile(
    r"^(?:物理第|\[?Page\s*|第)?\s*(\d+)\s*页?\]?(?:\s*[-–~～:..]+\s*(?:物理第|\[?Page\s*|第)?\s*(\d+)\s*页?\]?)?$",
    re.IGNORECASE,
)


def extract_all_pdf_pages_from_location(location: str | None) -> list[int]:
    """Extract ordered 1-based physical PDF candidate pages from explicit, list, or range strings."""
    raw = (location or "").strip()
    if not raw:
        return []
    range_m = re.search(
        r"(?:物理(?:第)?|\[?Pages?\s*|第|(?:\[|^|\b)pp?\.?\s*)\s*(\d{1,4})\s*[-–—~～]\s*(\d{1,4})",
        raw,
        re.IGNORECASE,
    )
    if range_m:
        a, b = int(range_m.group(1)), int(range_m.group(2))
        if 1 <= a <= b:
            return list(range(a, min(b, a + 15) + 1))
    m = _PHYSICAL_PAGE_RE.search(raw)
    if m:
        for grp in m.groups():
            if grp and grp.isdigit() and int(grp) >= 1:
                return [int(grp)]
    if "¶" not in raw and "." not in re.sub(r"(?i)\bpp?\.", "", raw):
        bm = _BARE_PAGE_LIST_RE.match(raw)
        if bm:
            stripped = re.sub(r"(?i)^\s*\[?\s*pp?\.?\s*|\s*\]?\s*$", "", raw)
            if re.fullmatch(r"\d{1,4}\s*[-–—~～]\s*\d{1,4}", stripped):
                lo_s, hi_s = re.split(r"[-–—~～]", stripped, maxsplit=1)
                lo, hi = int(lo_s.strip()), int(hi_s.strip())
                if 1 <= lo <= hi:
                    return list(range(lo, min(hi, lo + 15) + 1))
            pages = [int(tok) for tok in re.findall(r"\d{1,4}", stripped) if int(tok) >= 1]
            if pages:
                return pages
    return []


def extract_pdf_page_from_location(location: str | None) -> int | None:
    """Extract primary 1-based physical PDF page number from explicit or bare/range page strings."""
    pages = extract_all_pdf_pages_from_location(location)
    return pages[0] if pages else None


def _extract_para_meta(blk: ParsedBlock) -> tuple[str, int | None, int | None]:
    """Return `(para_label, para_no, pdf_page)` for a ParsedBlock."""
    pdf_page = extract_pdf_page_from_location(
        blk.section_title
    ) or extract_pdf_page_from_location(blk.location)
    pm = _PARA_SUFFIX_RE.search(blk.location)
    if pm:
        pno = int(pm.group(1))
        return f"¶{pno}", pno, pdf_page
    if blk.location.lower().startswith(("table ", "figure ")):
        return blk.location, None, pdf_page
    return blk.location, None, pdf_page


def _build_structured_blocks_and_toc(
    doc: ParsedDocument,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], int | None]:
    blocks_out: list[dict[str, Any]] = []
    toc_out: list[dict[str, Any]] = []
    max_pdf_page: int | None = None

    for idx, blk in enumerate(doc.blocks):
        para_label, para_no, pdf_page = _extract_para_meta(blk)
        if pdf_page is not None:
            max_pdf_page = pdf_page if max_pdf_page is None else max(max_pdf_page, pdf_page)
        sec_title = blk.section_title or "正文"
        page_marker = f"[Page {pdf_page}]" if pdf_page is not None else None
        blocks_out.append(
            {
                "block_index": idx,
                "section_title": sec_title,
                "para_label": para_label,
                "para_no": para_no,
                "location": blk.location,
                "pdf_page": pdf_page,
                "page_marker": page_marker,
                "text": blk.text,
                "quote_kind": "verbatim_quote",
                "is_target": False,
            }
        )

        if toc_out and toc_out[-1]["section_title"] == sec_title:
            sec_rec = toc_out[-1]
            sec_rec["block_count"] += 1
            sec_rec["end_block"] = idx
            if para_no is not None:
                sec_rec["_max_para"] = max(sec_rec["_max_para"], para_no)
                sec_rec["_min_para"] = min(sec_rec["_min_para"], para_no)
        else:
            toc_out.append(
                {
                    "section_title": sec_title,
                    "block_count": 1,
                    "pdf_page": pdf_page,
                    "start_block": idx,
                    "end_block": idx,
                    "_min_para": para_no if para_no is not None else 1,
                    "_max_para": para_no if para_no is not None else 1,
                    "_has_para": para_no is not None,
                }
            )

    for sec in toc_out:
        has_p = bool(sec.pop("_has_para", False))
        min_p = int(sec.pop("_min_para", 1))
        max_p = int(sec.pop("_max_para", 1))
        if has_p:
            sec["para_range"] = f"¶{min_p}" if min_p == max_p else f"¶{min_p}-¶{max_p}"
        else:
            sec["para_range"] = f"{sec['block_count']} 段"

    return blocks_out, toc_out, max_pdf_page


def _compact_toc_for_drawer(
    toc: list[dict[str, Any]],
    *,
    target_idx: int | None = None,
    max_items: int = 100,
) -> list[dict[str, Any]]:
    """Deduplicate and cap TOC entries for multi-hundred-page handbooks while preserving navigation."""
    if len(toc) <= max_items:
        return toc
    non_page_indices = [
        i
        for i, sec in enumerate(toc)
        if not _PURE_PAGE_HEADING_RE.match(sec["section_title"].strip())
    ]
    keep: set[int] = {0, len(toc) - 1}
    if target_idx is not None:
        for i, sec in enumerate(toc):
            if int(sec["start_block"]) <= target_idx <= int(sec["end_block"]):
                keep.add(i)
                break
    for idx in non_page_indices[: max_items - 12]:
        keep.add(idx)
    remaining_budget = max(8, max_items - len(keep))
    step = max(1, len(toc) // remaining_budget)
    for i in range(0, len(toc), step):
        keep.add(i)
        if len(keep) >= max_items:
            break
    return [toc[i] for i in sorted(keep)]


def _normalize_loc_key(s: str) -> str:
    return re.sub(r"[\s.:：·_-]+", " ", (s or "").strip().lower()).strip()


def _is_bare_page_spec(loc_clean: str) -> bool:
    if not loc_clean or "¶" in loc_clean:
        return False
    if "." in re.sub(r"(?i)\bpp?\.", "", loc_clean):
        return False
    return bool(_BARE_PAGE_LIST_RE.match(loc_clean))


def _pick_first_substantive_page_block(page_blocks: list[dict[str, Any]]) -> int:
    for b in page_blocks:
        txt = str(b.get("text") or "").strip()
        if len(txt) >= 16 and not txt.lower().startswith("contents lists available at"):
            return int(b["block_index"])
    return int(page_blocks[0]["block_index"])


def _match_location_to_block_index(
    blocks: list[dict[str, Any]],
    location: str,
) -> int | None:
    loc_clean = (location or "").strip()
    if not loc_clean or not blocks:
        return None
    norm_target = _normalize_loc_key(loc_clean)

    for blk in blocks:
        if _normalize_loc_key(blk["location"]) == norm_target:
            return int(blk["block_index"])

    para_m = re.search(r"¶\s*(\d+)", loc_clean)
    wanted_para = int(para_m.group(1)) if para_m else None
    wanted_pages = extract_all_pdf_pages_from_location(loc_clean)
    is_bare_page = _is_bare_page_spec(loc_clean)
    doc_has_pages = any(b.get("pdf_page") is not None for b in blocks)
    sec_part = re.sub(r"¶\s*\d+", "", loc_clean).strip()
    is_pure_page_sec = is_bare_page or bool(_PURE_PAGE_HEADING_RE.match(sec_part.strip("[] ")))
    norm_sec = _normalize_loc_key(sec_part)

    if wanted_pages and doc_has_pages:
        for wp in wanted_pages:
            page_blocks = [b for b in blocks if b["pdf_page"] == wp]
            if page_blocks:
                if wanted_para is not None:
                    for b in page_blocks:
                        if b["para_no"] == wanted_para:
                            return int(b["block_index"])
                    return int(page_blocks[0]["block_index"])
                return _pick_first_substantive_page_block(page_blocks)
        if is_pure_page_sec:
            return None

    if norm_sec and not is_pure_page_sec and not norm_sec.isdigit():
        sec_blocks = [
            b
            for b in blocks
            if norm_sec in _normalize_loc_key(b["section_title"])
            or (
                len(_normalize_loc_key(b["section_title"])) >= 3
                and _normalize_loc_key(b["section_title"]) in norm_sec
            )
            or norm_sec in _normalize_loc_key(re.sub(r"¶\s*\d+$", "", b["location"]))
        ]
        if sec_blocks:
            if wanted_para is not None:
                for b in sec_blocks:
                    if b["para_no"] == wanted_para:
                        return int(b["block_index"])
            return int(sec_blocks[0]["block_index"])
    elif norm_sec and norm_sec.isdigit() and not doc_has_pages:
        sec_blocks = [b for b in blocks if _normalize_loc_key(b["section_title"]) == norm_sec]
        if sec_blocks:
            return int(sec_blocks[0]["block_index"])

    if wanted_para is not None:
        for b in blocks:
            if b["para_no"] == wanted_para:
                return int(b["block_index"])
        if 1 <= wanted_para <= len(blocks):
            return wanted_para - 1

    return None


def _parse_int_range(spec: str | None, pattern: re.Pattern[str]) -> tuple[int, int] | None:
    s = (spec or "").strip()
    if not s:
        return None
    m = pattern.match(s)
    if not m:
        return None
    a = int(m.group(1))
    b = int(m.group(2)) if m.group(2) else a
    if a > b:
        a, b = b, a
    return max(1, a), max(1, b)
