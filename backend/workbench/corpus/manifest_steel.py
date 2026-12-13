"""Idempotent Literature Alignment Manifest (§3.2) and parsed Markdown (§3.1) generator for all domains."""

from __future__ import annotations

import json
from pathlib import Path
import re

from workbench.corpus.parsers import parse_html_to_markdown
from workbench.governance.store import domain_dir, utc_now_iso
from workbench.meta_schema.models import (
    LiteratureAlignmentManifest,
    LiteratureManifestEntry,
    SourceRecord,
    UnalignedSourceEntry,
)
from workbench.meta_schema.verbatim_matcher import normalize_doi_string

_MD_PDF_ROW_RE = re.compile(
    r"^\|\s*(?P<title>[^|]+?)\s*\|\s*\[[^\]]+\]\((?P<pdf>[^)]+)\)\s*\|\s*\[(?P<doi>[^\]]+)\]",
)
_STD_DOI_RE = re.compile(r"\b(10\.\d{4,9}/[-._;()/:A-Za-z0-9]+)")
_SPACED_DOI_LINE_RE = re.compile(r"DOI\s*[：:]\s*(10\.\s*\d{4,9}\s*/\s*[-._;()/:A-Za-z0-9 ]+)", re.IGNORECASE)
from workbench.corpus.manifest_helpers import (
    _extract_pdf_header_metadata,
    _normalize_kind,
    _normalize_title_key,
    _safe_slug,
    _sanitize_reading_status,
    _sha256_file,
    _write_parsed_file_for_entry,
)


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
