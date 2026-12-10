"""Idempotent Literature Alignment Manifest (§3.2) and parsed Markdown (§3.1) generator for all domains."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
from typing import Any
from urllib.parse import unquote

from workbench.corpus.parsers import (
    extract_jats_metadata_safe,
    parse_html_to_markdown,
    parse_jats_xml_to_markdown,
    parse_pdf_to_markdown,
    resolve_poppler_binary,
)
from workbench.governance.store import (
    domain_dir,
    read_domain_meta,
    read_release_bundle,
    utc_now_iso,
    write_literature_manifest,
)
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


def _build_steel_manifest(
    corpus_dir: Path,
    data_dir: Path,
    baseline_version: str,
    bundle_sources: list[SourceRecord],
) -> LiteratureAlignmentManifest:
    steel_ref_dir = corpus_dir / "raw/05/钢铁参考资料"
    steel_sup_dir = corpus_dir / "raw/05/补充文献与标准/钢铁分类与标准补充"
    parsed_dir = domain_dir(data_dir, "steel") / "parsed"
    parsed_dir.mkdir(parents=True, exist_ok=True)

    # Index all prefixed files in `raw/05/钢铁参考资料` (`P06_...`, `CN08_...`, `A02_...`, etc.)
    # along with PDF page-1 extracted DOI and untruncated formal title for 3-way alignment (prefix / DOI / title).
    prefixed_files: dict[str, Path] = {}
    title_by_prefix: dict[str, str] = {}
    doi_by_prefix: dict[str, str | None] = {}
    doi_to_codes: dict[str, list[str]] = {}
    title_key_to_codes: dict[str, list[str]] = {}

    for fpath in sorted(steel_ref_dir.rglob("*")):
        if not fpath.is_file() or fpath.name.startswith("."):
            continue
        m = re.match(r"^([A-Z]+\d+)_(.+)\.[A-Za-z0-9]+$", fpath.name)
        if not m:
            continue
        code_num, rest_title = m.group(1), m.group(2).replace("_", " ").strip()
        prefixed_files[code_num] = fpath

        ext_doi: str | None = None
        formal_title = rest_title
        if fpath.suffix.lower() == ".pdf":
            ext_doi, formal_title = _extract_pdf_header_metadata(fpath, rest_title)
        elif fpath.suffix.lower() in (".html", ".htm"):
            _md, html_title = parse_html_to_markdown(fpath, title_hint=rest_title)
            if html_title and len(html_title) > len(rest_title):
                formal_title = html_title

        title_by_prefix[code_num] = formal_title
        doi_by_prefix[code_num] = ext_doi
        if ext_doi:
            doi_to_codes.setdefault(ext_doi, []).append(code_num)
        for t_cand in {formal_title, rest_title}:
            t_key = _normalize_title_key(t_cand)
            if len(t_key) >= 12:
                bucket = title_key_to_codes.setdefault(t_key, [])
                if code_num not in bucket:
                    bucket.append(code_num)

    # Group bundle.sources by aligned code_number (1. prefix -> 2. DOI -> 3. formal title; never guessing!)
    grouped_bundle_sources: dict[str, list[SourceRecord]] = {}
    unaligned: list[UnalignedSourceEntry] = []

    for src in bundle_sources:
        if src.id == "S0":
            continue
        lf = (src.local_file or "").replace("\\", "/").strip()
        name_clean = (src.name or "").strip()
        src_doi = normalize_doi_string(src.doi)
        is_metadata_webpage = "/metadata/O" in lf
        code_num: str | None = None

        if not is_metadata_webpage:
            # 1) Align by code prefix (`P06`, `CN08`, etc.)
            if re.fullmatch(r"[A-Z]+\d+", name_clean) and name_clean in prefixed_files:
                code_num = name_clean
            elif lf:
                stem = Path(lf).stem
                m = re.match(r"^([A-Z]+\d+)(?:_|$)", stem)
                if m and m.group(1) in prefixed_files:
                    code_num = m.group(1)

            # 2) Align by normalized DOI (unique match only)
            if code_num is None and src_doi and len(doi_to_codes.get(src_doi, [])) == 1:
                code_num = doi_to_codes[src_doi][0]

            # 3) Align by normalized formal title (unique match only)
            if code_num is None and name_clean:
                t_key = _normalize_title_key(name_clean)
                if len(t_key) >= 12 and len(title_key_to_codes.get(t_key, [])) == 1:
                    code_num = title_key_to_codes[t_key][0]

        if code_num is not None:
            grouped_bundle_sources.setdefault(code_num, []).append(src)
        else:
            # Determine exact unaligned reason without guessing
            if "O01_page.json" in lf or "O02_page.json" in lf:
                reason = (
                    f"bundle.sources 原路径指向网页范围元数据 ({lf})，并非论文库 N07/N08 BREF 全文 PDF，论文库 raw/05 未收录该 metadata 目录"
                )
            elif lf:
                reason = f"bundle.sources 原路径 ({lf}) 在论文库 raw/05 中不存在对应编号、DOI 或标题原件"
            else:
                reason = "bundle.sources 未提供 local_file 与 DOI（v0.3 多书目聚合题录占位项，无单篇全文原件）"
            unaligned.append(
                UnalignedSourceEntry(
                    source_id=src.id,
                    code_number=name_clean if len(name_clean) <= 24 else src.id,
                    doi=src_doi,
                    title=name_clean or src.id,
                    kind=src.kind,
                    original_local_file=src.local_file,
                    reason=reason,
                )
            )

    entries: list[LiteratureManifestEntry] = []
    used_parsed_files: set[str] = set()

    for code_num in sorted(prefixed_files.keys()):
        fpath = prefixed_files[code_num]
        rel_corpus = fpath.relative_to(corpus_dir).as_posix()
        matched_srcs = grouped_bundle_sources.get(code_num, [])

        if matched_srcs:
            primary_src = matched_srcs[0]
            primary_sid = primary_src.id
            aliases = [s.id for s in matched_srcs[1:]]
            bundle_doi = next(
                (normalize_doi_string(s.doi) for s in matched_srcs if normalize_doi_string(s.doi)),
                None,
            )
            raw_title = (
                title_by_prefix[code_num]
                if primary_src.name.strip() == code_num
                or len(title_by_prefix[code_num]) > len(primary_src.name.strip())
                and _normalize_title_key(title_by_prefix[code_num]).startswith(
                    _normalize_title_key(primary_src.name.strip())[:20]
                )
                else primary_src.name.strip()
            )
            combined_reading = "；".join(
                dict.fromkeys(
                    s.reading_status.strip() for s in matched_srcs if s.reading_status.strip()
                )
            )
            reading_status = _sanitize_reading_status(
                combined_reading, "已按钢铁 0.4 条款/段落摘要核对"
            )
            kind = _normalize_kind(primary_src.kind, rel_corpus, raw_title)
            doi = bundle_doi or (doi_by_prefix.get(code_num) if kind == "research_article" else None)
        else:
            primary_sid = f"STEEL_{code_num}"
            aliases = []
            raw_title = title_by_prefix[code_num]
            reading_status = "钢铁参考资料包已收录原件，待按议题分章精读"
            kind = _normalize_kind("", rel_corpus, raw_title)
            doi = doi_by_prefix.get(code_num) if kind == "research_article" else None

        slug = f"steel_{code_num}"
        parsed_rel, resolved_title, readable, unreadable_reason = _write_parsed_file_for_entry(
            corpus_file=fpath,
            parsed_dir=parsed_dir,
            data_dir=data_dir,
            slug=slug,
            title_hint=raw_title,
        )
        if parsed_rel:
            used_parsed_files.add(Path(parsed_rel).name)

        entries.append(
            LiteratureManifestEntry(
                source_id=primary_sid,
                code_number=code_num,
                doi=doi,
                inclusion_status="included",
                exclusion_reason=None,
                sha256=_sha256_file(fpath),
                corpus_rel_path=rel_corpus,
                pdf_rel_path=None,
                parsed_rel_path=parsed_rel,
                title=resolved_title,
                kind=kind,
                reading_status=reading_status,
                readable=readable,
                unreadable_reason=unreadable_reason,
                alias_source_ids=aliases,
            )
        )

    # Also register supplementary steel standards/classification docs (excluding .webloc URL shortcuts)
    if steel_sup_dir.is_dir():
        for idx, fpath in enumerate(sorted(steel_sup_dir.rglob("*")), start=1):
            if not fpath.is_file() or fpath.name.startswith(".") or fpath.suffix.lower() == ".webloc":
                continue
            rel_corpus = fpath.relative_to(corpus_dir).as_posix()
            std_m = re.match(r"^(GB-T\s*[0-9.]+-\d{4})", fpath.stem)
            code_num = std_m.group(1).replace("GB-T", "GB/T").strip() if std_m else f"STEEL_SUP_{idx:02d}"
            sid = f"STEEL_SUP_{_safe_slug(fpath.stem)[:40]}"
            slug = _safe_slug(sid)
            parsed_rel, resolved_title, readable, unreadable_reason = _write_parsed_file_for_entry(
                corpus_file=fpath,
                parsed_dir=parsed_dir,
                data_dir=data_dir,
                slug=slug,
                title_hint=fpath.stem.replace("_", " "),
            )
            if parsed_rel:
                used_parsed_files.add(Path(parsed_rel).name)
            entries.append(
                LiteratureManifestEntry(
                    source_id=sid,
                    code_number=code_num,
                    doi=None,
                    inclusion_status="included",
                    exclusion_reason=None,
                    sha256=_sha256_file(fpath),
                    corpus_rel_path=rel_corpus,
                    pdf_rel_path=None,
                    parsed_rel_path=parsed_rel,
                    title=resolved_title,
                    kind="standard",
                    reading_status="钢铁分类与国家标准补充信息页/注释文件，供分类边界核对",
                    readable=readable,
                    unreadable_reason=unreadable_reason,
                )
            )

    for stale in parsed_dir.glob("*.md"):
        if stale.name not in used_parsed_files:
            stale.unlink()

    inc_cnt = sum(1 for e in entries if e.inclusion_status == "included")
    exc_cnt = sum(1 for e in entries if e.inclusion_status == "excluded_pending_review")
    scan_cnt = sum(1 for e in entries if e.inclusion_status == "included" and not e.readable)

    return LiteratureAlignmentManifest(
        domain_id="steel",
        baseline_version=baseline_version,
        generated_at=utc_now_iso(),
        summary={
            "included": inc_cnt,
            "excluded_pending_review": exc_cnt,
            "unaligned": len(unaligned),
            "unreadable_scan": scan_cnt,
        },
        entries=entries,
        unaligned_sources=unaligned,
    )


def _build_alu_or_lfp_manifest(
    domain_id: str,
    corpus_dir: Path,
    data_dir: Path,
    baseline_version: str,
    bundle_sources: list[SourceRecord],
) -> LiteratureAlignmentManifest:
    if domain_id == "alu":
        domain_corpus_root = corpus_dir / "raw/04/铝合金工艺本体/来源"
        sup_extra_files: list[Path] = []
    else:
        domain_corpus_root = corpus_dir / "raw/05/磷酸铁锂工艺本体/来源"
        sup_dir = corpus_dir / "raw/05/补充文献与标准/LFP标准补充"
        sup_extra_files = sorted(p for p in sup_dir.glob("*.pdf") if p.is_file()) if sup_dir.is_dir() else []

    papers_dir = domain_corpus_root / "01_研究论文"
    parsed_dir = domain_dir(data_dir, domain_id) / "parsed"
    parsed_dir.mkdir(parents=True, exist_ok=True)

    formal_index = json.loads((papers_dir / "正式论文证据索引.json").read_text(encoding="utf-8"))
    excl_json_path = next(papers_dir.glob("*排除*.json"))
    excl_data = json.loads(excl_json_path.read_text(encoding="utf-8"))
    excl_reasons_by_doi: dict[str, str] = {
        (normalize_doi_string(k) or k.lower()): str(v)
        for k, v in (excl_data.get("reasons") or {}).items()
    }
    excl_articles_by_doi: dict[str, dict[str, Any]] = {}
    for art in excl_data.get("articles") or []:
        d = normalize_doi_string(art.get("doi"))
        if d:
            excl_articles_by_doi[d] = art

    doi_to_pdf = _parse_pdf_catalog_md(papers_dir / "论文PDF目录.md", papers_dir, corpus_dir)
    # Also scan `原版PDF/` by DOI slug (`10.xxxx_yyyy.pdf`)
    orig_pdf_dir = papers_dir / "原版PDF"
    if orig_pdf_dir.is_dir():
        for pdf_f in sorted(orig_pdf_dir.glob("*.pdf")):
            stem_doi = pdf_f.stem.replace("_", "/", 1).lower()
            if stem_doi.startswith("10."):
                doi_to_pdf.setdefault(stem_doi, pdf_f)

    # Scan all JATS XMLs in `正式计入全文/` and `工序补充原文/` by DOI so XML is preferred as primary parsing source
    doi_to_xml: dict[str, Path] = {}
    for xml_dir in (papers_dir / "正式计入全文", papers_dir / "工序补充原文"):
        if not xml_dir.is_dir():
            continue
        for xml_f in sorted(xml_dir.glob("*.xml")):
            x_doi, _pmc, _ttl = extract_jats_metadata_safe(xml_f)
            if x_doi:
                doi_to_xml[x_doi] = xml_f

    formal_by_doi: dict[str, dict[str, Any]] = {}
    formal_by_filename: dict[str, dict[str, Any]] = {}
    for art in formal_index.get("articles") or []:
        d = normalize_doi_string(art.get("doi"))
        if d:
            formal_by_doi[d] = art
        lf_name = Path(str(art.get("local_file") or "")).name
        if lf_name:
            formal_by_filename[lf_name] = art

    def _resolve_bundle_source_file(src: SourceRecord) -> Path | None:
        lf = (src.local_file or "").replace("\\", "/").strip()
        if lf:
            rel_clean = lf[len("来源/") :] if lf.startswith("来源/") else lf
            for base_try in (domain_corpus_root, papers_dir):
                cand = base_try / rel_clean
                if cand.is_file():
                    # If DOI has an XML counterpart in `正式计入全文`/`工序补充原文`, prefer XML as primary!
                    d_norm = normalize_doi_string(src.doi)
                    if cand.suffix.lower() == ".pdf" and d_norm and d_norm in doi_to_xml:
                        return doi_to_xml[d_norm]
                    return cand

        d_norm = normalize_doi_string(src.doi)
        if d_norm:
            if d_norm in doi_to_xml:
                return doi_to_xml[d_norm]
            if d_norm in formal_by_doi:
                cand = papers_dir / str(formal_by_doi[d_norm].get("local_file") or "")
                if cand.is_file():
                    return cand
            if d_norm in excl_articles_by_doi:
                cand = papers_dir / str(excl_articles_by_doi[d_norm].get("local_file") or "")
                if cand.is_file():
                    return cand
            if d_norm in doi_to_pdf:
                return doi_to_pdf[d_norm]

        # Standard number matching for LFP L1/L2/L3
        title_str = src.name or ""
        std_dir = domain_corpus_root / "02_国内标准与行业文件"
        if std_dir.is_dir():
            for std_code, pat in (
                ("001-2022", "T-SNLCY 001-2022"),
                ("002-2022", "T-SNLCY 002-2022"),
                ("1027-2024", "YS-T 1027-2024"),
            ):
                if std_code in title_str:
                    matches = sorted(std_dir.glob(f"*{pat}*.pdf"))
                    if matches:
                        return matches[0]
        return None

    # Group bundle.sources by canonical resolved file path (so duplicate DOI entries like A1 + AL_DOI_... merge cleanly)
    by_resolved_file: dict[Path, list[SourceRecord]] = {}
    unaligned: list[UnalignedSourceEntry] = []

    for src in bundle_sources:
        if src.id == "S0":
            continue
        resolved_path = _resolve_bundle_source_file(src)
        if resolved_path is None:
            d_norm = normalize_doi_string(src.doi)
            if src.url and src.url.startswith("http") and not src.local_file:
                if d_norm:
                    reason = f"仅登记 Crossref/DOI 链接 ({d_norm}) 与摘要（{src.reading_status or '无全文'}），论文库未收录全文原件"
                else:
                    reason = f"仅登记外部 URL ({src.url})，无 local_file 与 DOI，论文库未收录本地原件"
            else:
                reason = "未记录标准 DOI 与 local_file（仅存 PII 或题录线索），论文库未收录对应全文原件"
            unaligned.append(
                UnalignedSourceEntry(
                    source_id=src.id,
                    code_number=d_norm or src.id,
                    doi=d_norm,
                    title=src.name or src.id,
                    kind=src.kind,
                    original_local_file=src.local_file,
                    reason=reason,
                )
            )
            continue
        by_resolved_file.setdefault(resolved_path.resolve(), []).append(src)

    entries: list[LiteratureManifestEntry] = []
    registered_paths: set[Path] = set()
    registered_dois: set[str] = set()
    used_parsed_files: set[str] = set()

    def _pick_primary_source(srcs: list[SourceRecord]) -> tuple[SourceRecord, list[str]]:
        # Prefer explicit ALP_/LFPP_/LFPE_/LFPM_/ALE_/ALM_/LR_/EIA_/L1..L3 over short legacy alias A1/L4
        ranked = sorted(
            srcs,
            key=lambda s: (
                0 if s.local_file else 1,
                0 if len(s.id) >= 4 or s.id in ("L1", "L2", "L3") else 1,
                s.id,
            ),
        )
        primary = ranked[0]
        aliases = [s.id for s in srcs if s.id != primary.id]
        return primary, aliases

    def _register_file_entry(
        fpath: Path,
        *,
        source_id: str,
        aliases: list[str],
        code_number: str,
        doi: str | None,
        title_hint: str,
        kind: ManifestSourceKind,
        reading_status: str,
        inclusion_status: str,
        exclusion_reason: str | None,
    ) -> None:
        abs_p = fpath.resolve()
        registered_paths.add(abs_p)
        if doi:
            registered_dois.add(doi)
        # Also mark duplicate top-level copies or counterpart PDF as registered so we don't double-count
        pdf_rel_path: str | None = None
        if fpath.suffix.lower() == ".xml":
            pdf_cand: Path | None = None
            if doi and doi in doi_to_pdf:
                pdf_cand = doi_to_pdf[doi]
            else:
                same_stem_pdf = fpath.with_suffix(".pdf")
                if same_stem_pdf.is_file():
                    pdf_cand = same_stem_pdf
            if pdf_cand and pdf_cand.is_file():
                registered_paths.add(pdf_cand.resolve())
                pdf_rel_path = pdf_cand.relative_to(corpus_dir).as_posix()

        rel_corpus = fpath.relative_to(corpus_dir).as_posix()
        if inclusion_status == "excluded_pending_review":
            parsed_rel = None
            resolved_title = title_hint
            if fpath.suffix.lower() == ".xml" and (not resolved_title or resolved_title == fpath.stem):
                _x_doi, _x_pmc, x_ttl = extract_jats_metadata_safe(fpath)
                if x_ttl:
                    resolved_title = x_ttl
            readable = True
            unreadable_reason = None
        else:
            slug = _safe_slug(source_id)
            parsed_rel, resolved_title, readable, unreadable_reason = _write_parsed_file_for_entry(
                corpus_file=fpath,
                parsed_dir=parsed_dir,
                data_dir=data_dir,
                slug=slug,
                title_hint=title_hint,
            )
            if parsed_rel:
                used_parsed_files.add(Path(parsed_rel).name)

        entries.append(
            LiteratureManifestEntry(
                source_id=source_id,
                code_number=code_number,
                doi=doi,
                inclusion_status=inclusion_status,  # type: ignore[arg-type]
                exclusion_reason=exclusion_reason,
                sha256=_sha256_file(fpath),
                corpus_rel_path=rel_corpus,
                pdf_rel_path=pdf_rel_path,
                parsed_rel_path=parsed_rel,
                title=resolved_title or title_hint or fpath.stem,
                kind=kind,
                reading_status=reading_status,
                readable=readable,
                unreadable_reason=unreadable_reason,
                alias_source_ids=aliases,
            )
        )

    # 1. Register all aligned bundle.sources entries
    for abs_fpath, srcs in by_resolved_file.items():
        primary, aliases = _pick_primary_source(srcs)
        d_norm = next(
            (normalize_doi_string(s.doi) for s in srcs if normalize_doi_string(s.doi)),
            None,
        )
        if d_norm is None and abs_fpath.suffix.lower() == ".xml":
            d_norm, _pmc, _ttl = extract_jats_metadata_safe(abs_fpath)

        formal_art = (
            formal_by_doi.get(d_norm)
            if d_norm
            else formal_by_filename.get(abs_fpath.name)
        )
        is_excluded = bool(d_norm and d_norm in excl_reasons_by_doi)
        inc_status = "excluded_pending_review" if is_excluded else "included"
        exc_reason = excl_reasons_by_doi.get(d_norm) if (is_excluded and d_norm) else None

        # Derive code_number
        if primary.id in ("L1", "L2", "L3"):
            std_m = re.match(r"^([A-Z]+/[A-Z]+\s*[0-9.-]+)", primary.name)
            code_num = std_m.group(1) if std_m else primary.id
        elif primary.doi and not d_norm:
            # Non-DOI journal/report citation string stored in legacy `doi` field
            code_num = primary.doi.strip()[:80]
        elif abs_fpath.stem.upper().startswith("PMC"):
            code_num = abs_fpath.stem.upper()
        elif d_norm:
            code_num = d_norm
        else:
            code_num = primary.id

        title_hint = (
            (formal_art or {}).get("title")
            or (excl_articles_by_doi.get(d_norm or "", {})).get("title")
            or primary.name
        )
        if formal_art:
            m_secs = ", ".join(formal_art.get("method_sections") or [])
            r_secs = ", ".join(formal_art.get("result_sections") or [])
            sec_desc = f"已读方法与结果章节（方法：{m_secs or '正文'}；结果：{r_secs or '正文'}）"
        else:
            sec_desc = "已核对本体取证对应章节/条款"

        reading_status = _sanitize_reading_status(primary.reading_status, sec_desc)
        if is_excluded:
            reading_status = f"已核对研究对象范围并标记候选排除（{exc_reason}）"

        _register_file_entry(
            abs_fpath,
            source_id=primary.id,
            aliases=aliases,
            code_number=code_num,
            doi=d_norm,
            title_hint=str(title_hint),
            kind=_normalize_kind(primary.kind, abs_fpath.as_posix(), str(title_hint)),
            reading_status=reading_status,
            inclusion_status=inc_status,
            exclusion_reason=exc_reason,
        )

    # 2. Register remaining `正式论文证据索引.json` included papers not yet in `bundle.sources`
    prefix_tag = "ALU" if domain_id == "alu" else "LFP"
    for art in formal_index.get("articles") or []:
        d_norm = normalize_doi_string(art.get("doi"))
        if d_norm and d_norm in registered_dois:
            continue
        lf_rel = str(art.get("local_file") or "")
        fpath = (papers_dir / lf_rel).resolve()
        if d_norm and d_norm in doi_to_xml:
            fpath = doi_to_xml[d_norm].resolve()
        if not fpath.is_file() or fpath in registered_paths:
            continue
        digest10 = hashlib.sha256((d_norm or fpath.name).encode("utf-8")).hexdigest()[:10]
        sid = f"{prefix_tag}P_{digest10}"
        code_num = str(art.get("pmcid") or d_norm or fpath.stem)
        m_secs = ", ".join(art.get("method_sections") or [])
        r_secs = ", ".join(art.get("result_sections") or [])
        reading_status = f"已核对正式论文证据索引章节（方法：{m_secs or '正文'}；结果：{r_secs or '正文'}）"
        _register_file_entry(
            fpath,
            source_id=sid,
            aliases=[],
            code_number=code_num,
            doi=d_norm,
            title_hint=str(art.get("title") or fpath.stem),
            kind="research_article",
            reading_status=reading_status,
            inclusion_status="included",
            exclusion_reason=None,
        )

    # 3. Register remaining explicitly excluded papers from `*排除*.json`
    for d_norm, art in sorted(excl_articles_by_doi.items()):
        if d_norm in registered_dois:
            continue
        lf_rel = str(art.get("local_file") or "")
        fpath = (papers_dir / lf_rel).resolve()
        if not fpath.is_file():
            exc_cand = (papers_dir / "候选排除待复核" / Path(lf_rel).name).resolve()
            if exc_cand.is_file():
                fpath = exc_cand
        if not fpath.is_file() or fpath in registered_paths:
            continue
        digest10 = hashlib.sha256(d_norm.encode("utf-8")).hexdigest()[:10]
        sid = f"{prefix_tag}_EXCL_{digest10}"
        exc_reason = excl_reasons_by_doi.get(d_norm) or "非本域制造工艺主对象，候选排除待复核"
        _register_file_entry(
            fpath,
            source_id=sid,
            aliases=[],
            code_number=str(art.get("pmcid") or d_norm),
            doi=d_norm,
            title_hint=str(art.get("title") or fpath.stem),
            kind="research_article",
            reading_status=f"初筛核对主题后排除待复核（{exc_reason}）",
            inclusion_status="excluded_pending_review",
            exclusion_reason=exc_reason,
        )

    # 4. Register remaining included standards / handbooks / metrology reference files in 02/03/04 (+ LFP标准补充)
    non_paper_files: list[Path] = []
    for subdir_name in ("02_国内标准与行业文件", "03_工艺技术与企业手册", "04_国际技术与计量参考"):
        sdir = domain_corpus_root / subdir_name
        if sdir.is_dir():
            for fp in sorted(sdir.iterdir()):
                if fp.is_file() and fp.suffix.lower() in (".pdf", ".html", ".htm", ".xml"):
                    non_paper_files.append(fp)
    non_paper_files.extend(sup_extra_files)
    # Mark top-level duplicate standard/paper copies in `磷酸铁锂工艺本体/来源/` by SHA-256 so we don't duplicate L1/L2/L3/L4
    existing_shas = {e.sha256 for e in entries}

    for fp in non_paper_files:
        if fp.resolve() in registered_paths:
            continue
        f_sha = _sha256_file(fp)
        if f_sha in existing_shas:
            registered_paths.add(fp.resolve())
            continue
        existing_shas.add(f_sha)
        sid = f"{prefix_tag}_REF_{_safe_slug(fp.stem)[:40]}"
        std_m = re.match(r"^((?:GB-T|T-SNLCY|YS-T|JCGM|BIPM)[A-Za-z0-9_ .-]{2,25})", fp.stem)
        code_num = (
            std_m.group(1).replace("GB-T_", "GB/T ").replace("GB-T ", "GB/T ").strip(" _-")
            if std_m
            else fp.stem[:40]
        )
        _register_file_entry(
            fp,
            source_id=sid,
            aliases=[],
            code_number=code_num,
            doi=None,
            title_hint=fp.stem.replace("_", " "),
            kind=_normalize_kind("", fp.as_posix(), fp.stem),
            reading_status="领域参考标准/手册原件，供术语边界与计量单位核对",
            inclusion_status="included",
            exclusion_reason=None,
        )

    # 5. Register all remaining candidate-excluded XMLs in `候选排除待复核/` (NEVER generating parsed text!)
    cand_excl_dir = papers_dir / "候选排除待复核"
    inc_xml_names = {
        p.name for p in (papers_dir / "正式计入全文").glob("*.xml")
    } if (papers_dir / "正式计入全文").is_dir() else set()
    if cand_excl_dir.is_dir():
        for xml_fp in sorted(cand_excl_dir.iterdir()):
            if not xml_fp.is_file() or xml_fp.name.startswith(".") or xml_fp.name in inc_xml_names:
                continue
            if xml_fp.resolve() in registered_paths:
                continue
            x_doi, x_pmc, x_ttl = extract_jats_metadata_safe(xml_fp)
            norm_x_doi = normalize_doi_string(x_doi)
            if norm_x_doi and norm_x_doi in registered_dois:
                continue
            f_sha = _sha256_file(xml_fp)
            if f_sha in existing_shas:
                continue
            existing_shas.add(f_sha)
            sid = f"{prefix_tag}_CAND_EXCL_{_safe_slug(xml_fp.stem)[:36]}"
            code_num = x_pmc or norm_x_doi or xml_fp.stem
            exc_reason = (
                excl_reasons_by_doi.get(norm_x_doi)
                if (norm_x_doi and norm_x_doi in excl_reasons_by_doi)
                else "位于论文库 01_研究论文/候选排除待复核 目录，未列入正式论文证据索引，待领域负责人复核"
            )
            _register_file_entry(
                xml_fp,
                source_id=sid,
                aliases=[],
                code_number=code_num,
                doi=norm_x_doi,
                title_hint=x_ttl or xml_fp.stem,
                kind="research_article",
                reading_status="初筛候选池未计入全文，列为候选排除待复核",
                inclusion_status="excluded_pending_review",
                exclusion_reason=exc_reason,
            )

    for stale in parsed_dir.glob("*.md"):
        if stale.name not in used_parsed_files:
            stale.unlink()

    inc_cnt = sum(1 for e in entries if e.inclusion_status == "included")
    exc_cnt = sum(1 for e in entries if e.inclusion_status == "excluded_pending_review")
    scan_cnt = sum(1 for e in entries if e.inclusion_status == "included" and not e.readable)

    return LiteratureAlignmentManifest(
        domain_id=domain_id,
        baseline_version=baseline_version,
        generated_at=utc_now_iso(),
        summary={
            "included": inc_cnt,
            "excluded_pending_review": exc_cnt,
            "unaligned": len(unaligned),
            "unreadable_scan": scan_cnt,
        },
        entries=entries,
        unaligned_sources=unaligned,
    )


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
                kind=_normalize_manifest_kind(src.kind),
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


def build_domain_corpus_artifacts(
    domain_id: str,
    corpus_dir: Path,
    data_dir: Path,
) -> LiteratureAlignmentManifest:
    """Build and write `literature-manifest.json` + `parsed/*.md` for a single domain."""
    corpus_dir = corpus_dir.resolve()
    meta = read_domain_meta(data_dir, domain_id)
    head_ver = str(meta["head_version"])
    bundle = read_release_bundle(data_dir, domain_id, head_ver, apply_annotations=False)

    if domain_id == "steel" and (corpus_dir / "raw/02").is_dir():
        manifest = _build_steel_manifest(corpus_dir, data_dir, head_ver, bundle.sources)
    elif domain_id in ("alu", "lfp") and (corpus_dir / "raw").is_dir():
        manifest = _build_alu_or_lfp_manifest(
            domain_id, corpus_dir, data_dir, head_ver, bundle.sources
        )
    else:
        manifest = _build_generic_domain_manifest(
            domain_id, corpus_dir, data_dir, head_ver, bundle.sources
        )

    write_literature_manifest(data_dir, domain_id, manifest)
    return manifest


def build_all_corpus_artifacts(
    corpus_dir: Path,
    data_dir: Path,
    domains: tuple[str, ...] | None = None,
) -> dict[str, LiteratureAlignmentManifest]:
    """Build literature alignment manifests and `included` parsed texts for all requested (or registered) domains."""
    corpus_dir = corpus_dir.resolve()
    if not corpus_dir.is_dir():
        raise FileNotFoundError(f"Corpus directory not found: {corpus_dir}")
    from workbench.governance.store import list_domains

    target_domains = (
        domains
        if domains is not None
        else tuple(str(d["id"]) for d in list_domains(data_dir))
    )
    out: dict[str, LiteratureAlignmentManifest] = {}
    for did in target_domains:
        out[did] = build_domain_corpus_artifacts(did, corpus_dir, data_dir)
    return out
