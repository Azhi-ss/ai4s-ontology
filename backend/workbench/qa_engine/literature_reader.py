"""Read-only TOC/paragraph literature reader and strict PDF path resolver (EXTRACTION-SPEC §3, §5.3, §8.3)."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Literal

from workbench.meta_schema.models import (
    LiteratureAlignmentManifest,
    LiteratureManifestEntry,
    UnalignedSourceEntry,
)
from workbench.meta_schema.verbatim_matcher import (
    ParsedBlock,
    ParsedDocument,
    VerbatimAmbiguityError,
    locate_quote_in_document,
    normalize_doi_string,
    parse_structured_markdown,
)
from workbench.qa_engine.graph_loader import (
    safe_domain_dir as _safe_domain_dir,
    validate_path_segment as _validate_path_segment,
)

SourceFormat = Literal["XML", "PDF", "HTML", "OTHER"]


def read_domain_literature_manifest(
    data_dir: Path, domain_id: str
) -> LiteratureAlignmentManifest | None:
    """Read `domains/<domain_id>/literature-manifest.json` without importing governance layer."""
    path = _safe_domain_dir(data_dir, domain_id) / "literature-manifest.json"
    if not path.is_file():
        return None
    return LiteratureAlignmentManifest.model_validate_json(path.read_text(encoding="utf-8"))


_PHYSICAL_PAGE_RE = re.compile(
    r"物理第\s*(\d+)\s*页|\[Page\s*(\d+)\]|(?:^|\b)Page\s*(\d+)\b|第\s*(\d+)\s*页|(?:^|\b)p\.\s*(\d+)\b",
    re.IGNORECASE,
)
_PARA_SUFFIX_RE = re.compile(r"(?:^|\s)¶(\d+)\s*$")
_PARA_SPEC_RANGE_RE = re.compile(r"^¶?\s*(\d+)\s*(?:[-–~～:..]+\s*¶?\s*(\d+))?$")
_PAGE_SPEC_RANGE_RE = re.compile(
    r"^(?:物理第|\[?Page\s*|第)?\s*(\d+)\s*页?\]?(?:\s*[-–~～:..]+\s*(?:物理第|\[?Page\s*|第)?\s*(\d+)\s*页?\]?)?$",
    re.IGNORECASE,
)


class LiteratureAccessDeniedError(PermissionError):
    """Raised when attempting to access an excluded paper or traverse outside corpus_dir."""

    def __init__(self, message: str, *, code: str = "access_denied") -> None:
        super().__init__(message)
        self.code = code


class LiteratureNotFoundError(FileNotFoundError):
    """Raised when a source_id is not an included literature entry or lacks a requested file."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "not_found",
        unaligned_entry: UnalignedSourceEntry | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.unaligned_entry = unaligned_entry


def extract_pdf_page_from_location(location: str | None) -> int | None:
    """Extract a 1-based physical PDF page number from a location string if present."""
    raw = (location or "").strip()
    if not raw:
        return None
    m = _PHYSICAL_PAGE_RE.search(raw)
    if not m:
        return None
    for grp in m.groups():
        if grp and grp.isdigit():
            page_no = int(grp)
            if page_no >= 1:
                return page_no
    return None


def infer_source_format(entry: LiteratureManifestEntry) -> SourceFormat:
    """Return canonical primary source file format (`XML` | `PDF` | `HTML` | `OTHER`)."""
    ext = Path(entry.corpus_rel_path or "").suffix.lower()
    if ext == ".xml":
        return "XML"
    if ext == ".pdf":
        return "PDF"
    if ext in (".html", ".htm"):
        return "HTML"
    return "OTHER"


def entry_pdf_rel_path(entry: LiteratureManifestEntry) -> str | None:
    """Return relative corpus PDF path for an entry if it has a primary or companion `.pdf`."""
    if entry.pdf_rel_path and entry.pdf_rel_path.strip().lower().endswith(".pdf"):
        return entry.pdf_rel_path.strip()
    if entry.corpus_rel_path and entry.corpus_rel_path.strip().lower().endswith(".pdf"):
        return entry.corpus_rel_path.strip()
    return None


def entry_has_pdf(
    entry: LiteratureManifestEntry,
    corpus_dir: Path | None = None,
    *,
    verify_disk: bool = False,
    extra_vault_dir: Path | None = None,
) -> bool:
    """Check whether an included entry has an available original PDF."""
    rel_pdf = entry_pdf_rel_path(entry)
    if not rel_pdf:
        return False
    if not verify_disk or corpus_dir is None:
        return True
    try:
        raw_rel = Path(rel_pdf)
        if raw_rel.is_absolute():
            return False
        roots = [corpus_dir.resolve()]
        if extra_vault_dir is not None:
            roots.insert(0, extra_vault_dir.resolve())
        for root in roots:
            resolved = (root / raw_rel).resolve()
            if (
                resolved.is_relative_to(root)
                and resolved != root
                and resolved.suffix.lower() == ".pdf"
                and resolved.is_file()
            ):
                return True
        return False
    except OSError:
        # Inside OS sandbox where corpus_dir is intentionally unmounted, trust manifest SHA-verified entry
        return True


def build_pdf_unavailable_reason(entry: LiteratureManifestEntry, has_pdf: bool) -> str | None:
    """Return human-friendly explanation when an included entry has no previewable PDF."""
    if has_pdf:
        return None
    fmt = infer_source_format(entry)
    if fmt == "XML":
        return "该文献为 XML 全文入库，请查看解析原文"
    if fmt == "HTML":
        return "该文献为 HTML 标准/手册页入库，无随包原版 PDF，请查看解析原文"
    return "论文库未随包提供该文献的原版 PDF，请查看解析原文"


def resolve_included_manifest_entry(
    manifest: LiteratureAlignmentManifest | None,
    domain_id: str,
    source_id: str,
) -> LiteratureManifestEntry:
    """Strictly resolve an `included` manifest entry by source_id/alias/code_number/DOI, rejecting excluded entries."""
    q = (source_id or "").strip()
    if not q:
        raise LiteratureNotFoundError("source_id 不能为空", code="invalid_source_id")
    if "/" in q or "\\" in q or ".." in q:
        # Allow DOI lookup like 10.1038/s41467-018-03324-7 only when it is a normalized DOI, never path traversal
        if ".." in q or "\\" in q or not normalize_doi_string(q):
            raise LiteratureAccessDeniedError(
                f"非法文献标识 {source_id!r}：禁止路径分隔符或目录穿越。",
                code="invalid_source_id",
            )

    if manifest is None:
        raise LiteratureNotFoundError(
            f"领域 {domain_id!r} 尚未生成文献对齐清单（literature-manifest.json）。",
            code="manifest_missing",
        )

    norm_doi = normalize_doi_string(q)

    # 1. Exact primary/alias source_id match among `included` entries first
    for entry in manifest.entries:
        if entry.inclusion_status != "included":
            continue
        if q == entry.source_id or q in entry.alias_source_ids:
            return entry

    # 2. Check if it explicitly matches an `excluded_pending_review` entry by primary/alias source_id
    for entry in manifest.entries:
        if entry.inclusion_status == "excluded_pending_review":
            if q == entry.source_id or q in entry.alias_source_ids:
                raise LiteratureAccessDeniedError(
                    f"文献 {entry.source_id!r} 处于候选排除待复核状态（excluded_pending_review），不计入正式本体取证与问答范围。",
                    code="excluded_pending_review",
                )

    # 3. Secondary match by code_number or normalized DOI among `included`
    q_low = q.lower()
    for entry in manifest.entries:
        if entry.inclusion_status != "included":
            continue
        if entry.code_number and entry.code_number.strip().lower() == q_low:
            return entry
        if norm_doi and entry.doi and entry.doi.strip().lower() == norm_doi:
            return entry

    # 4. Secondary match among `excluded_pending_review` -> reject with 403 / PermissionError
    for entry in manifest.entries:
        if entry.inclusion_status == "excluded_pending_review":
            if entry.code_number and entry.code_number.strip().lower() == q_low:
                raise LiteratureAccessDeniedError(
                    f"文献 {entry.source_id!r}（{entry.code_number}）处于候选排除待复核状态（excluded_pending_review），禁止访问。",
                    code="excluded_pending_review",
                )
            if norm_doi and entry.doi and entry.doi.strip().lower() == norm_doi:
                raise LiteratureAccessDeniedError(
                    f"文献 {entry.source_id!r}（DOI: {entry.doi}）处于候选排除待复核状态（excluded_pending_review），禁止访问。",
                    code="excluded_pending_review",
                )

    # 5. Check `unaligned_sources` for structured not-bundled diagnostic
    for unaligned in manifest.unaligned_sources:
        if (
            q == unaligned.source_id
            or (unaligned.code_number and unaligned.code_number.strip().lower() == q_low)
            or (norm_doi and unaligned.doi and unaligned.doi.strip().lower() == norm_doi)
        ):
            raise LiteratureNotFoundError(
                f"文献 {unaligned.source_id!r} 原件未随论文库收录（{unaligned.reason}），无本地解析原文与原版 PDF。",
                code="unaligned_not_bundled",
                unaligned_entry=unaligned,
            )

    raise LiteratureNotFoundError(
        f"在领域 {domain_id!r} 正式计入文献清单中未找到文献 {source_id!r}。",
        code="not_found",
    )


def _load_vault_manifest(extra_vault_dir: Path | None) -> LiteratureAlignmentManifest | None:
    if extra_vault_dir is None:
        return None
    mpath = extra_vault_dir.resolve() / "literature-manifest.json"
    if not mpath.is_file():
        return None
    try:
        return LiteratureAlignmentManifest.model_validate_json(mpath.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None


def resolve_verified_pdf_path(
    *,
    data_dir: Path,
    corpus_dir: Path,
    domain_id: str,
    source_id: str,
    extra_vault_dir: Path | None = None,
) -> tuple[LiteratureManifestEntry, Path]:
    """Strictly resolve an `included` paper's original PDF path inside `corpus_dir` (or session `extra_vault_dir`)."""
    _validate_path_segment(domain_id, "domain_id")
    _validate_path_segment(source_id, "source_id")
    vault_manifest = _load_vault_manifest(extra_vault_dir)
    entry: LiteratureManifestEntry | None = None
    from_vault = False
    if vault_manifest is not None:
        try:
            entry = resolve_included_manifest_entry(vault_manifest, domain_id, source_id)
            from_vault = True
        except LiteratureNotFoundError:
            entry = None

    if entry is None:
        manifest = read_domain_literature_manifest(data_dir, domain_id)
        entry = resolve_included_manifest_entry(manifest, domain_id, source_id)

    rel_pdf = entry_pdf_rel_path(entry)
    if not rel_pdf:
        reason = build_pdf_unavailable_reason(entry, False) or "该文献无随包原版 PDF"
        raise LiteratureNotFoundError(reason, code="pdf_unavailable")

    raw_rel = Path(rel_pdf)
    if raw_rel.is_absolute():
        raise LiteratureAccessDeniedError(
            "非法文献 PDF 路径：禁止使用绝对路径。",
            code="path_traversal_blocked",
        )

    search_roots: list[Path] = []
    if from_vault and extra_vault_dir is not None:
        search_roots.append(extra_vault_dir.resolve())
    search_roots.append(corpus_dir.resolve())

    for root in search_roots:
        resolved_pdf = (root / raw_rel).resolve()
        if not resolved_pdf.is_relative_to(root) or resolved_pdf == root:
            raise LiteratureAccessDeniedError(
                "检测到路径穿越越界访问，已拒绝读取论文库目录外文件。",
                code="path_traversal_blocked",
            )
        if resolved_pdf.suffix.lower() != ".pdf":
            raise LiteratureAccessDeniedError(
                "仅允许流式预览后缀为 .pdf 的原版文献文件。",
                code="invalid_pdf_extension",
            )
        if root.is_dir() and resolved_pdf.is_file():
            return entry, resolved_pdf

    raise LiteratureNotFoundError(
        f"原版 PDF 文件在当前论文库路径下不存在：{entry.source_id}",
        code="pdf_file_missing",
    )


def _load_parsed_doc_for_entry(
    data_dir: Path,
    domain_id: str,
    entry: LiteratureManifestEntry,
    *,
    extra_vault_dir: Path | None = None,
) -> ParsedDocument | None:
    if entry.inclusion_status != "included" or not entry.parsed_rel_path:
        return None
    raw_rel = Path(entry.parsed_rel_path)
    if raw_rel.is_absolute():
        return None
    if extra_vault_dir is not None:
        vault_real = extra_vault_dir.resolve()
        vault_papers = (vault_real / "papers").resolve()
        vault_sources = (vault_real / "sources").resolve()
        vcand = (vault_real / raw_rel).resolve()
        if (vcand.is_relative_to(vault_papers) or vcand.is_relative_to(vault_sources)) and vcand.is_file():
            return parse_structured_markdown(
                vcand.read_text(encoding="utf-8"), source_id=entry.source_id
            )
    data_real = data_dir.resolve()
    ddir = _safe_domain_dir(data_real, domain_id).resolve()
    parsed_root = (ddir / "parsed").resolve()
    candidate = (data_real / raw_rel).resolve()
    if not candidate.is_file():
        candidate = (ddir / raw_rel).resolve()
    if not candidate.is_relative_to(parsed_root) or not candidate.is_file():
        return None
    return parse_structured_markdown(
        candidate.read_text(encoding="utf-8"),
        source_id=entry.source_id,
    )


def _extract_para_meta(blk: ParsedBlock) -> tuple[str, int | None, int | None]:
    """Return `(para_label, para_no, pdf_page)` for a ParsedBlock."""
    pdf_page = extract_pdf_page_from_location(blk.section_title) or extract_pdf_page_from_location(
        blk.location
    )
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
    sec_index_by_title: dict[str, int] = {}
    max_pdf_page: int | None = None

    for idx, blk in enumerate(doc.blocks):
        para_label, para_no, pdf_page = _extract_para_meta(blk)
        if pdf_page is not None:
            max_pdf_page = pdf_page if max_pdf_page is None else max(max_pdf_page, pdf_page)
        sec_title = blk.section_title or "正文"
        page_marker = f"[Page {pdf_page}]" if pdf_page is not None else None
        b_dict: dict[str, Any] = {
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
        blocks_out.append(b_dict)

        if (
            toc_out
            and toc_out[-1]["section_title"] == sec_title
        ):
            sec_rec = toc_out[-1]
            sec_rec["block_count"] += 1
            sec_rec["end_block"] = idx
            if para_no is not None:
                sec_rec["_max_para"] = max(sec_rec["_max_para"], para_no)
                sec_rec["_min_para"] = min(sec_rec["_min_para"], para_no)
        else:
            sec_index_by_title.setdefault(sec_title, len(toc_out))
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


def _normalize_loc_key(s: str) -> str:
    return re.sub(r"[\s.:：·_-]+", " ", (s or "").strip().lower()).strip()


def _match_location_to_block_index(
    blocks: list[dict[str, Any]],
    location: str,
) -> int | None:
    loc_clean = (location or "").strip()
    if not loc_clean or not blocks:
        return None
    norm_target = _normalize_loc_key(loc_clean)

    # 1. Exact location match
    for blk in blocks:
        if _normalize_loc_key(blk["location"]) == norm_target:
            return int(blk["block_index"])

    # 2. Extract optional ¶n and section/page part
    para_m = re.search(r"¶\s*(\d+)", loc_clean)
    wanted_para = int(para_m.group(1)) if para_m else None
    wanted_page = extract_pdf_page_from_location(loc_clean)
    sec_part = re.sub(r"¶\s*\d+", "", loc_clean).strip()
    norm_sec = _normalize_loc_key(sec_part)

    if wanted_page is not None:
        page_blocks = [b for b in blocks if b["pdf_page"] == wanted_page]
        if page_blocks:
            if wanted_para is not None:
                for b in page_blocks:
                    if b["para_no"] == wanted_para:
                        return int(b["block_index"])
            return int(page_blocks[0]["block_index"])

    if norm_sec:
        sec_blocks = [
            b
            for b in blocks
            if norm_sec in _normalize_loc_key(b["section_title"])
            or _normalize_loc_key(b["section_title"]) in norm_sec
            or norm_sec in _normalize_loc_key(b["location"])
        ]
        if sec_blocks:
            if wanted_para is not None:
                for b in sec_blocks:
                    if b["para_no"] == wanted_para:
                        return int(b["block_index"])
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


def read_included_paper(
    *,
    data_dir: Path,
    domain_id: str,
    source_id: str,
    version: str | None = None,
    corpus_dir: Path | None = None,
    verify_pdf_on_disk: bool = False,
    toc_only: bool = False,
    section: str | None = None,
    location: str | None = None,
    paragraphs: str | None = None,
    page: str | None = None,
    quote: str | None = None,
    window: int = 1,
    full: bool = False,
    return_all_blocks: bool = False,
    max_blocks_default: int = 24,
    extra_vault_dir: Path | None = None,
) -> dict[str, Any]:
    """Read TOC, metadata, and targeted or full paragraphs of an `included` domain paper."""
    vault_manifest = _load_vault_manifest(extra_vault_dir)
    manifest: LiteratureAlignmentManifest | None = None
    entry: LiteratureManifestEntry | None = None
    if vault_manifest is not None:
        try:
            entry = resolve_included_manifest_entry(vault_manifest, domain_id, source_id)
            manifest = vault_manifest
        except LiteratureNotFoundError:
            entry = None

    if entry is None:
        manifest = read_domain_literature_manifest(data_dir, domain_id)
        entry = resolve_included_manifest_entry(manifest, domain_id, source_id)
    fmt = infer_source_format(entry)
    has_pdf = entry_has_pdf(
        entry,
        corpus_dir,
        verify_disk=verify_pdf_on_disk,
        extra_vault_dir=extra_vault_dir,
    )
    pdf_unavail_reason = build_pdf_unavailable_reason(entry, has_pdf)
    pdf_url = (
        f"/api/v1/domains/{domain_id}/literature/{entry.source_id}/pdf"
        if has_pdf
        else None
    )

    doc = _load_parsed_doc_for_entry(
        data_dir,
        domain_id,
        entry,
        extra_vault_dir=extra_vault_dir,
    )
    if doc is None or not doc.blocks:
        empty_reason = (
            entry.unreadable_reason
            or ("该文献为扫描件或无文本层 PDF，暂无解析文本，请切换预览原版 PDF。" if has_pdf else "该文献暂无解析文本。")
        )
        return {
            "domain_id": domain_id,
            "version": version or (manifest.baseline_version if manifest else ""),
            "source_id": entry.source_id,
            "code_number": entry.code_number,
            "alias_source_ids": entry.alias_source_ids,
            "title": entry.title,
            "doi": entry.doi,
            "kind": entry.kind,
            "reading_status": entry.reading_status,
            "inclusion_status": entry.inclusion_status,
            "source_format": fmt,
            "has_pdf": has_pdf,
            "pdf_url": pdf_url,
            "pdf_page_count": None,
            "pdf_unavailable_reason": pdf_unavail_reason,
            "readable": False,
            "has_parsed_text": False,
            "unreadable_reason": entry.unreadable_reason,
            "availability_note": empty_reason,
            "total_blocks": 0,
            "target_block_index": None,
            "target_pdf_page": extract_pdf_page_from_location(location),
            "matched_location": None,
            "highlight_quote": None,
            "toc": [],
            "sections": [],
            "blocks": [],
        }

    all_blocks, toc, max_pdf_page = _build_structured_blocks_and_toc(doc)
    target_idx: int | None = None
    highlight_quote: str | None = None

    # 1. Try verbatim quote match first (exact -> normalized -> formula_projected)
    clean_quote = (quote or "").strip()
    if clean_quote:
        candidates_q = [clean_quote]
        stripped_ell = clean_quote.rstrip("…. ")
        if stripped_ell != clean_quote and len(stripped_ell) >= 12:
            candidates_q.append(stripped_ell)
        for cq in candidates_q:
            try:
                vm = locate_quote_in_document(doc, cq)
            except VerbatimAmbiguityError:
                vm = None
            if vm is not None:
                highlight_quote = vm.matched_quote
                matched_idx = _match_location_to_block_index(all_blocks, vm.location)
                if matched_idx is not None:
                    target_idx = matched_idx
                    break
        if target_idx is None:
            # Substring fallback within blocks if normalized quote was partial
            q_low = stripped_ell.lower()
            if len(q_low) >= 8:
                for b in all_blocks:
                    if q_low in b["text"].lower():
                        target_idx = int(b["block_index"])
                        highlight_quote = stripped_ell
                        break

    # 2. Try location match if target_idx not yet found
    if target_idx is None and location:
        target_idx = _match_location_to_block_index(all_blocks, location)

    if target_idx is not None and 0 <= target_idx < len(all_blocks):
        all_blocks[target_idx]["is_target"] = True
        if highlight_quote:
            all_blocks[target_idx]["highlight_quote"] = highlight_quote

    target_pdf_page: int | None = None
    if target_idx is not None and 0 <= target_idx < len(all_blocks):
        target_pdf_page = all_blocks[target_idx]["pdf_page"]
    if target_pdf_page is None:
        target_pdf_page = extract_pdf_page_from_location(location)
    if target_pdf_page is None and page:
        pr = _parse_int_range(page, _PAGE_SPEC_RANGE_RE)
        if pr:
            target_pdf_page = pr[0]

    matched_location = (
        all_blocks[target_idx]["location"]
        if target_idx is not None and 0 <= target_idx < len(all_blocks)
        else None
    )

    if toc_only:
        selected_blocks: list[dict[str, Any]] = []
    else:
        has_explicit_filter = any(
            bool((x or "").strip()) for x in (section, paragraphs, page, location, quote)
        )
        candidates = list(all_blocks)

        if page and page.strip():
            p_range = _parse_int_range(page, _PAGE_SPEC_RANGE_RE)
            if p_range is None:
                raise ValueError(f"无效物理页码范围格式: {page!r}（示例: '4' 或 '4-6'）")
            p_lo, p_hi = p_range
            candidates = [
                b
                for b in candidates
                if b["pdf_page"] is not None and p_lo <= int(b["pdf_page"]) <= p_hi
            ]

        if section and section.strip():
            norm_s = _normalize_loc_key(section)
            candidates = [
                b
                for b in candidates
                if norm_s in _normalize_loc_key(b["section_title"])
                or norm_s in _normalize_loc_key(b["location"])
            ]

        if paragraphs and paragraphs.strip():
            para_range = _parse_int_range(paragraphs, _PARA_SPEC_RANGE_RE)
            if para_range is None:
                raise ValueError(f"无效段落范围格式: {paragraphs!r}（示例: '¶1-¶5' 或 '3'）")
            lo, hi = para_range
            if (section and section.strip()) or (page and page.strip()):
                by_local = [
                    b
                    for b in candidates
                    if b["para_no"] is not None and lo <= int(b["para_no"]) <= hi
                ]
                candidates = by_local if by_local else candidates[max(0, lo - 1) : hi]
            else:
                if hi <= len(all_blocks):
                    candidates = all_blocks[max(0, lo - 1) : hi]
                else:
                    candidates = [
                        b
                        for b in candidates
                        if b["para_no"] is not None and lo <= int(b["para_no"]) <= hi
                    ]

        if return_all_blocks:
            selected_blocks = candidates if (section or paragraphs or page) else all_blocks
        elif target_idx is not None and not (section or paragraphs or page):
            win = max(0, int(window))
            lo_idx = max(0, target_idx - win)
            hi_idx = min(len(all_blocks), target_idx + win + 1)
            selected_blocks = all_blocks[lo_idx:hi_idx]
        elif full:
            selected_blocks = candidates if has_explicit_filter else all_blocks
        elif has_explicit_filter:
            selected_blocks = candidates[:max_blocks_default]
        else:
            # Default compact overview: first few blocks (e.g. Abstract / Page 1) + full TOC
            selected_blocks = all_blocks[: min(6, max_blocks_default)]

    availability_note: str | None = None
    if pdf_unavail_reason:
        availability_note = pdf_unavail_reason

    return {
        "domain_id": domain_id,
        "version": version or (manifest.baseline_version if manifest else ""),
        "source_id": entry.source_id,
        "code_number": entry.code_number,
        "alias_source_ids": entry.alias_source_ids,
        "title": entry.title,
        "doi": entry.doi,
        "kind": entry.kind,
        "reading_status": entry.reading_status,
        "inclusion_status": entry.inclusion_status,
        "source_format": fmt,
        "has_pdf": has_pdf,
        "pdf_url": pdf_url,
        "pdf_page_count": max_pdf_page,
        "pdf_unavailable_reason": pdf_unavail_reason,
        "readable": True,
        "has_parsed_text": True,
        "unreadable_reason": None,
        "availability_note": availability_note,
        "total_blocks": len(all_blocks),
        "returned_blocks": len(selected_blocks),
        "truncated_blocks": len(selected_blocks) < len(all_blocks),
        "target_block_index": target_idx,
        "target_pdf_page": target_pdf_page,
        "matched_location": matched_location,
        "highlight_quote": highlight_quote,
        "toc": toc,
        "sections": toc,
        "blocks": selected_blocks,
    }


def __getattr__(name: str) -> Any:
    if name == "search_included_literature":
        from workbench.qa_engine.literature_search import search_included_literature

        return search_included_literature
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
