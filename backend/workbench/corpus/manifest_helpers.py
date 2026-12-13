"""Idempotent Literature Alignment Manifest (§3.2) and parsed Markdown (§3.1) generator for all domains."""

from __future__ import annotations

import hashlib
from pathlib import Path
import re
import subprocess
from urllib.parse import unquote

from workbench.corpus.parsers import (
    parse_html_to_markdown,
    parse_jats_xml_to_markdown,
    parse_pdf_to_markdown,
    resolve_poppler_binary,
)
from workbench.governance.store import domain_dir, utc_now_iso
from workbench.meta_schema.models import (
    LiteratureAlignmentManifest,
    LiteratureManifestEntry,
    ManifestSourceKind,
    SourceRecord,
    UnalignedSourceEntry,
)
from workbench.meta_schema.verbatim_matcher import normalize_doi_string

_MD_PDF_ROW_RE = re.compile(
    r"^\|\s*(?P<title>[^|]+?)\s*\|\s*\[[^\]]+\]\((?P<pdf>[^)]+)\)\s*\|\s*\[(?P<doi>[^\]]+)\]",
)
_STD_DOI_RE = re.compile(r"\b(10\.\d{4,9}/[-._;()/:A-Za-z0-9]+)")
_SPACED_DOI_LINE_RE = re.compile(r"DOI\s*[：:]\s*(10\.\s*\d{4,9}\s*/\s*[-._;()/:A-Za-z0-9 ]+)", re.IGNORECASE)


def _normalize_title_key(title: str) -> str:
    return re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", (title or "").lower())


def _extract_pdf_header_metadata(pdf_path: Path, fallback_title: str) -> tuple[str | None, str]:
    """Extract normalized DOI and untruncated formal title from PDF metadata + first 2 pages."""
    pdfinfo_bin = resolve_poppler_binary("pdfinfo")
    pdftotext_bin = resolve_poppler_binary("pdftotext")

    info_text = ""
    page_text = ""
    try:
        info_proc = subprocess.run(
            [pdfinfo_bin, str(pdf_path)],
            capture_output=True,
            text=True,
            check=False,
        )
        info_text = info_proc.stdout or ""
    except OSError:
        info_text = ""

    try:
        txt_proc = subprocess.run(
            [pdftotext_bin, "-f", "1", "-l", "2", str(pdf_path), "-"],
            capture_output=True,
            text=True,
            check=False,
        )
        page_text = txt_proc.stdout or ""
    except OSError:
        page_text = ""

    # 1. Extract DOI (standard or Chinese spaced `DOI：10. 13228/...`)
    extracted_doi: str | None = None
    combined = f"{info_text}\n{page_text}"
    for m in _STD_DOI_RE.finditer(combined):
        cand = normalize_doi_string(m.group(1).rstrip(".,;)]}"))
        if cand:
            extracted_doi = cand
            break
    if extracted_doi is None:
        spaced_m = _SPACED_DOI_LINE_RE.search(page_text)
        if spaced_m:
            compact_doi = re.sub(r"\s+", "", spaced_m.group(1)).rstrip(".,;)]}")
            extracted_doi = normalize_doi_string(compact_doi)

    # 2. Recover untruncated formal title when filename stem was truncated
    resolved_title = fallback_title.strip()
    meta_title = ""
    for line in info_text.splitlines():
        if line.startswith("Title:"):
            meta_title = " ".join(line[6:].split()).strip()
            break

    fb_norm = _normalize_title_key(resolved_title)
    meta_norm = _normalize_title_key(meta_title)
    if (
        meta_title
        and len(meta_title) >= 12
        and not meta_title.lower().startswith(("untitled", "microsoft word"))
        and not meta_title.lower().endswith((".pdf", ".doc", ".docx"))
    ):
        if (fb_norm and len(fb_norm) >= 20 and meta_norm.startswith(fb_norm[:20])) or (
            len(meta_title) > len(resolved_title) and fb_norm and meta_norm.startswith(fb_norm[:12])
        ):
            resolved_title = meta_title

    if resolved_title == fallback_title.strip() and len(resolved_title) >= 90 and page_text:
        prefix_probe = _normalize_title_key(resolved_title[:60])
        if len(prefix_probe) >= 20:
            for raw_para in re.split(r"\r?\n\s*\r?\n", page_text[:2500]):
                collapsed = " ".join(raw_para.split()).strip()
                if 20 <= len(collapsed) <= 320 and _normalize_title_key(collapsed).startswith(prefix_probe):
                    resolved_title = collapsed
                    break

    return extracted_doi, resolved_title


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _normalize_kind(raw_kind: str, rel_path: str = "", title: str = "") -> ManifestSourceKind:
    k = (raw_kind or "").strip().lower()
    if k in ("standard", "handbook", "industrial_doc", "interview", "project_design", "research_article"):
        # Re-classify EIA reports or handbooks if legacy bundle marked them loosely
        if "环评" in title or "环境影响" in title or "稳增长" in title or "规范条件" in title:
            return "industrial_doc"
        if "手册" in title or "指南" in title and "标准" not in title and k == "standard":
            if "系数手册" in title or "产品手册" in title or "实用指南" in title:
                return "handbook"
        return k  # type: ignore[return-value]
    if k in (
        "downloaded_paper_body",
        "peer_reviewed_original_research",
        "conference_original_research",
        "institute_experimental_report",
    ):
        return "research_article"
    if k in ("industry_handbook", "industry_technical_handbook", "industry_technical_article"):
        return "handbook"
    if k in ("government_disclosed_eia",):
        return "industrial_doc"
    if "02_国内标准" in rel_path or "标准" in rel_path:
        if "环境影响" in rel_path or "环评" in rel_path or "稳增长" in rel_path or "规范条件" in rel_path:
            return "industrial_doc"
        return "standard"
    if "03_工艺技术与企业手册" in rel_path:
        return "handbook"
    if "04_国际技术与计量参考" in rel_path:
        if any(tok in rel_path for tok in ("BREF", "指南")):
            return "handbook"
        return "standard"
    return "research_article"


def _sanitize_reading_status(raw_status: str, fallback: str) -> str:
    s = (raw_status or "").strip()
    if not s or s == "全文已下载":
        return fallback
    return s.replace("全文已下载", "已获取原件")


def _safe_slug(text: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", text.strip())
    cleaned = cleaned.strip("_.")
    return cleaned[:90] or "doc"


def _parse_pdf_catalog_md(md_path: Path, papers_dir: Path, corpus_dir: Path) -> dict[str, Path]:
    """Parse `论文PDF目录.md` into `doi_lower -> absolute PDF Path`."""
    doi_to_pdf: dict[str, Path] = {}
    if not md_path.is_file():
        return doi_to_pdf
    for line in md_path.read_text(encoding="utf-8").splitlines():
        m = _MD_PDF_ROW_RE.match(line.strip())
        if not m:
            continue
        doi = normalize_doi_string(m.group("doi"))
        rel_pdf = unquote(m.group("pdf").strip())
        pdf_candidate = (papers_dir / rel_pdf).resolve()
        if doi and pdf_candidate.is_file() and str(pdf_candidate).startswith(str(corpus_dir.resolve())):
            doi_to_pdf[doi] = pdf_candidate
    return doi_to_pdf


def _write_parsed_file_for_entry(
    *,
    corpus_file: Path,
    parsed_dir: Path,
    data_dir: Path,
    slug: str,
    title_hint: str,
) -> tuple[str | None, str, bool, str | None]:
    """Generate parsed Markdown for an `included` file; return `(parsed_rel_path, resolved_title, readable, unreadable_reason)`."""
    suffix = corpus_file.suffix.lower()
    out_path = parsed_dir / f"{slug}.md"

    if suffix == ".xml":
        md_text, extracted_title = parse_jats_xml_to_markdown(corpus_file, title_hint=title_hint)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(md_text, encoding="utf-8")
        return (
            out_path.relative_to(data_dir).as_posix(),
            extracted_title or title_hint,
            True,
            None,
        )

    if suffix == ".pdf":
        res = parse_pdf_to_markdown(corpus_file, title_hint=title_hint)
        if not res.readable or res.markdown is None:
            if out_path.exists():
                out_path.unlink()
            return None, title_hint or corpus_file.stem, False, res.unreadable_reason
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(res.markdown, encoding="utf-8")
        return (
            out_path.relative_to(data_dir).as_posix(),
            title_hint or corpus_file.stem,
            True,
            None,
        )

    if suffix in (".html", ".htm"):
        md_text, extracted_title = parse_html_to_markdown(corpus_file, title_hint=title_hint)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(md_text, encoding="utf-8")
        return (
            out_path.relative_to(data_dir).as_posix(),
            title_hint or extracted_title,
            True,
            None,
        )

    return None, title_hint or corpus_file.stem, False, f"不支持的全文后缀：{suffix}"

sha256_file = _sha256_file


def _build_generic_domain_manifest(
    domain_id: str,
    corpus_dir: Path,
    data_dir: Path,
    baseline_version: str,
    bundle_sources: list[SourceRecord],
) -> LiteratureAlignmentManifest:
    """Domain-agnostic corpus manifest builder for any newly registered domain."""
    parsed_dir = domain_dir(data_dir, domain_id) / "parsed"
    parsed_dir.mkdir(parents=True, exist_ok=True)
    domain_corpus_root = (
        corpus_dir / "domains" / domain_id
        if (corpus_dir / "domains" / domain_id).is_dir()
        else corpus_dir / domain_id
    )

    entries: list[LiteratureManifestEntry] = []
    unaligned: list[UnalignedSourceEntry] = []
    used_parsed_files: set[str] = set()

    for src in bundle_sources:
        if src.id == "S0":
            continue
        lf = (src.local_file or "").replace("\\", "/").strip()
        cand = (domain_corpus_root / lf) if (lf and domain_corpus_root.is_dir()) else None
        if cand is None or not cand.is_file():
            d_norm = normalize_doi_string(src.doi)
            unaligned.append(
                UnalignedSourceEntry(
                    source_id=src.id,
                    code_number=d_norm or src.id,
                    doi=d_norm,
                    title=src.name or src.id,
                    kind=src.kind,
                    original_local_file=src.local_file,
                    reason="论文库未收录对应本地全文原件",
                )
            )
            continue
        slug = _safe_slug(src.id)
        parsed_rel, resolved_title, readable, unreadable_reason = _write_parsed_file_for_entry(
            corpus_file=cand,
            parsed_dir=parsed_dir,
            data_dir=data_dir,
            slug=slug,
            title_hint=src.name or cand.stem,
        )
        if parsed_rel:
            used_parsed_files.add(Path(parsed_rel).name)
        d_norm = normalize_doi_string(src.doi)
        entries.append(
            LiteratureManifestEntry(
                source_id=src.id,
                code_number=src.code_number or d_norm or src.id,
                doi=d_norm,
                inclusion_status="included",
                exclusion_reason=None,
                sha256=_sha256_file(cand),
                corpus_rel_path=cand.relative_to(corpus_dir).as_posix(),
                pdf_rel_path=cand.relative_to(corpus_dir).as_posix() if cand.suffix.lower() == ".pdf" else None,
                parsed_rel_path=parsed_rel,
                title=resolved_title or src.name or cand.stem,
                kind=_normalize_kind(src.kind),
                reading_status=src.reading_status or "已对齐全文",
                readable=readable,
                unreadable_reason=unreadable_reason,
            )
        )

    for stale in parsed_dir.glob("*.md"):
        if stale.name not in used_parsed_files:
            stale.unlink()

    inc_cnt = sum(1 for e in entries if e.inclusion_status == "included")
    scan_cnt = sum(1 for e in entries if e.inclusion_status == "included" and not e.readable)
    return LiteratureAlignmentManifest(
        domain_id=domain_id,
        baseline_version=baseline_version,
        generated_at=utc_now_iso(),
        summary={
            "included": inc_cnt,
            "excluded_pending_review": 0,
            "unaligned": len(unaligned),
            "unreadable_scan": scan_cnt,
        },
        entries=entries,
        unaligned_sources=unaligned,
    )
