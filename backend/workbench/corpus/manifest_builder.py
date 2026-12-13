"""Idempotent Literature Alignment Manifest (§3.2) and parsed Markdown (§3.1) generator for all domains."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
from typing import Any

from workbench.corpus.parsers import extract_jats_metadata_safe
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
from workbench.corpus.manifest_helpers import (
    _build_generic_domain_manifest,
    _normalize_kind,
    _parse_pdf_catalog_md,
    _safe_slug,
    _sanitize_reading_status,
    _sha256_file,
    _write_parsed_file_for_entry,
)
from workbench.corpus.manifest_steel import _build_steel_manifest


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
