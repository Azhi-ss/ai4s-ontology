"""Domain literature upload, listing, and post-extraction OA paper archival (EXTRACTION-SPEC §3, ADR 0012)."""

from __future__ import annotations

from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
import threading
from typing import Any, Iterator

from workbench.corpus.parsers import (
    extract_jats_metadata_safe,
    parse_jats_xml_to_markdown,
    parse_pdf_to_markdown,
)
from workbench.extraction.academic_search import (
    normalize_pmcid,
    run_verify_file,
    unwrap_oai_pmh_article_if_present,
)
from workbench.extraction.path_safety import (
    UnsafeWorkspacePathError,
    resolve_contained_no_symlink,
    safe_write_bytes_no_symlink,
    validate_safe_source_id,
)
from workbench.governance.store import (
    domain_dir,
    read_domain_meta,
    read_literature_manifest,
    utc_now_iso,
    write_literature_manifest,
)
from workbench.meta_schema.models import (
    LiteratureAlignmentManifest,
    LiteratureManifestEntry,
)
from workbench.meta_schema.verbatim_matcher import (
    normalize_doi_string,
    parse_structured_markdown,
)
from workbench.qa_engine.literature_reader import entry_has_pdf, infer_source_format

MAX_LITERATURE_UPLOAD_BYTES = 50 * 1024 * 1024  # 50 MB
_DOMAIN_SLUG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
_MANIFEST_THREAD_LOCKS_GUARD = threading.Lock()
_MANIFEST_THREAD_LOCKS: dict[str, threading.Lock] = {}


@contextmanager
def _domain_manifest_lock(data_dir: Path, domain_id: str) -> Iterator[None]:
    """Serialize read-modify-write updates to `domains/<domain_id>/literature-manifest.json`."""
    ddir = domain_dir(data_dir.resolve(), domain_id)
    ddir.mkdir(parents=True, exist_ok=True)
    lock_key = str(ddir)
    with _MANIFEST_THREAD_LOCKS_GUARD:
        tlock = _MANIFEST_THREAD_LOCKS.setdefault(lock_key, threading.Lock())
    with tlock:
        lfile = ddir / ".manifest.lock"
        fd = os.open(str(lfile), os.O_CREAT | os.O_RDWR, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield
        finally:
            try:
                fcntl.flock(fd, fcntl.LOCK_UN)
            except OSError:
                pass
            try:
                os.close(fd)
            except OSError:
                pass


class LiteratureUploadValidationError(ValueError):
    """Raised when an uploaded literature file fails path, format, or magic-header validation."""


class LiteratureUploadTooLargeError(ValueError):
    """Raised when an uploaded literature file exceeds MAX_LITERATURE_UPLOAD_BYTES."""


def validate_domain_slug(domain_id: str) -> str:
    """Strictly validate `domain_id` against path traversal and unsafe characters."""
    cleaned = (domain_id or "").strip()
    if (
        not cleaned
        or ".." in cleaned
        or "/" in cleaned
        or "\\" in cleaned
        or not _DOMAIN_SLUG_RE.fullmatch(cleaned)
    ):
        raise LiteratureUploadValidationError(
            f"非法领域标识 {domain_id!r}：仅允许 1..64 位字母、数字、下划线或连字符，严禁路径穿越。"
        )
    return cleaned


def _recompute_manifest_summary(manifest: LiteratureAlignmentManifest) -> None:
    manifest.summary = {
        "included": sum(1 for e in manifest.entries if e.inclusion_status == "included"),
        "excluded_pending_review": sum(
            1 for e in manifest.entries if e.inclusion_status == "excluded_pending_review"
        ),
        "unaligned": len(manifest.unaligned_sources),
        "unreadable_scan": sum(
            1
            for e in manifest.entries
            if e.inclusion_status == "included" and not e.readable
        ),
    }


def _load_or_init_domain_manifest(
    data_dir: Path, domain_id: str
) -> LiteratureAlignmentManifest:
    existing = read_literature_manifest(data_dir, domain_id)
    if existing is not None:
        return existing
    baseline_ver = "0.0.0"
    try:
        meta = read_domain_meta(data_dir, domain_id)
        baseline_ver = str(meta.get("head_version") or "0.0.0")
    except FileNotFoundError:
        baseline_ver = "0.0.0"
    manifest = LiteratureAlignmentManifest(
        domain_id=domain_id,
        baseline_version=baseline_ver,
        generated_at=utc_now_iso(),
        summary={
            "included": 0,
            "excluded_pending_review": 0,
            "unaligned": 0,
            "unreadable_scan": 0,
        },
        entries=[],
        unaligned_sources=[],
    )
    return manifest


def serialize_manifest_entry_for_api(
    entry: LiteratureManifestEntry, corpus_dir: Path | None = None
) -> dict[str, Any]:
    """Serialize a `LiteratureManifestEntry` into a rich frontend-friendly dictionary."""
    has_pdf = entry_has_pdf(entry, corpus_dir, verify_disk=corpus_dir is not None)
    upload_status = (
        "unreadable_scan"
        if (entry.inclusion_status == "included" and not entry.readable)
        else entry.inclusion_status
    )
    return {
        "source_id": entry.source_id,
        "code_number": entry.code_number,
        "doi": entry.doi,
        "title": entry.title,
        "kind": entry.kind,
        "inclusion_status": entry.inclusion_status,
        "exclusion_reason": entry.exclusion_reason,
        "upload_status": upload_status,
        "readable": entry.readable,
        "unreadable_reason": entry.unreadable_reason,
        "source_format": infer_source_format(entry),
        "has_pdf": has_pdf,
        "has_parsed_text": bool(entry.readable and entry.parsed_rel_path),
        "is_uploaded": bool(
            entry.corpus_rel_path and entry.corpus_rel_path.startswith("uploaded/")
        ),
        "reading_status": entry.reading_status,
        "sha256": entry.sha256,
        "corpus_rel_path": entry.corpus_rel_path,
        "parsed_rel_path": entry.parsed_rel_path,
    }


def list_domain_literature(
    *,
    data_dir: Path,
    corpus_dir: Path,
    domain_id: str,
) -> dict[str, Any]:
    """List registered literature entries for an existing or cold-start domain."""
    did = validate_domain_slug(domain_id)
    manifest = read_literature_manifest(data_dir, did)
    if manifest is None:
        return {
            "domain_id": did,
            "baseline_version": "0.0.0",
            "summary": {
                "included": 0,
                "excluded_pending_review": 0,
                "unaligned": 0,
                "unreadable_scan": 0,
            },
            "entries": [],
        }
    return {
        "domain_id": did,
        "baseline_version": manifest.baseline_version,
        "summary": manifest.summary,
        "entries": [
            serialize_manifest_entry_for_api(e, corpus_dir=corpus_dir)
            for e in manifest.entries
        ],
    }


def _assert_not_in_raw_corpus(target_path: Path, corpus_root: Path) -> None:
    """Enforce hard boundary: uploaded/fetched files must sit under `corpus_dir/uploaded/` and NEVER touch `corpus_dir/raw/`."""
    resolved = target_path.resolve()
    uploaded_root = (corpus_root / "uploaded").resolve()
    raw_root = (corpus_root / "raw").resolve()
    if not resolved.is_relative_to(uploaded_root) or resolved == uploaded_root:
        raise LiteratureUploadValidationError(
            "检测到路径越界：上传文献必须位于共享论文库 uploaded/ 子目录内。"
        )
    if resolved == raw_root or resolved.is_relative_to(raw_root):
        raise LiteratureUploadValidationError(
            "禁止写入论文库只读 raw/ 目录！"
        )


def _validate_and_normalize_upload_bytes(
    *,
    filename: str,
    content: bytes,
    max_upload_bytes: int = MAX_LITERATURE_UPLOAD_BYTES,
) -> tuple[str, str, str, bytes]:
    """Validate uploaded filename, size, magic header, and unwrap OAI-PMH if XML."""
    raw_fname = (filename or "").strip()
    if not raw_fname:
        raise LiteratureUploadValidationError("上传文件名不能为空。")
    if ".." in raw_fname or "/" in raw_fname or "\\" in raw_fname or "\x00" in raw_fname:
        raise LiteratureUploadValidationError(
            f"非法上传文件名 {raw_fname!r}：禁止包含路径分隔符或目录穿越段 `..`。"
        )
    if not content:
        raise LiteratureUploadValidationError("上传文件内容为空。")
    if len(content) > max_upload_bytes:
        raise LiteratureUploadTooLargeError(
            f"上传文献大小超过上限（{len(content):,} > {max_upload_bytes:,} 字节）。"
        )
    ext = Path(raw_fname).suffix.lower()
    if ext == ".pdf":
        expected_fmt = "pdf"
        canonical_ext = ".pdf"
    elif ext in (".xml", ".nxml"):
        expected_fmt = "xml"
        canonical_ext = ".xml"
    else:
        raise LiteratureUploadValidationError(
            f"不支持的文献后缀 {ext!r}：仅支持上传 PDF (.pdf) 或 JATS XML (.xml)。"
        )

    final_bytes = content
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_file = Path(tmpdir) / f"verify{canonical_ext}"
        tmp_file.write_bytes(final_bytes)
        verify_res = run_verify_file(tmp_file, expected_fmt)
        if not verify_res.get("format_matches"):
            raise LiteratureUploadValidationError(
                f"真实文件头核验未通过（期望 {expected_fmt.upper()}，实际检测为 {verify_res.get('detected_format')!r}）："
                "拒绝收录伪装后缀、损坏文件或 HTML 登录/验证页。"
            )
        if expected_fmt == "xml":
            try:
                final_bytes = unwrap_oai_pmh_article_if_present(final_bytes)
            except Exception as exc:  # noqa: BLE001
                raise LiteratureUploadValidationError(
                    f"JATS XML / OAI-PMH 结构解析失败：{exc}"
                ) from exc

    return raw_fname, expected_fmt, canonical_ext, final_bytes


def upload_domain_literature(
    *,
    data_dir: Path,
    corpus_dir: Path,
    domain_id: str,
    filename: str,
    content: bytes,
    doi: str | None = None,
    title: str | None = None,
    code_number: str | None = None,
    max_upload_bytes: int = MAX_LITERATURE_UPLOAD_BYTES,
) -> dict[str, Any]:
    """Validate, archive to `corpus_dir/uploaded/<domain_id>/`, parse `[¶n]` Markdown, and register in manifest."""
    did = validate_domain_slug(domain_id)
    raw_fname, expected_fmt, canonical_ext, final_bytes = (
        _validate_and_normalize_upload_bytes(
            filename=filename,
            content=content,
            max_upload_bytes=max_upload_bytes,
        )
    )

    sha256_hex = hashlib.sha256(final_bytes).hexdigest()
    source_id = f"UP_{sha256_hex[:10]}"
    norm_doi_in = normalize_doi_string(doi)

    with _domain_manifest_lock(data_dir, did):
        manifest = _load_or_init_domain_manifest(data_dir, did)

        def _check_manifest_conflicts(
            check_doi: str | None, check_code_num: str | None = None
        ) -> dict[str, Any] | None:
            excl = manifest.find_excluded_entry(
                doi=check_doi, code_number=check_code_num
            )
            if excl is not None:
                raise LiteratureUploadValidationError(
                    f"该文献（{excl.source_id}，DOI={excl.doi or check_doi}）在当前领域清单中处于候选排除待复核（excluded_pending_review），禁止绕过排除清单上传。"
                )
            for existing in manifest.entries:
                same_sha = existing.sha256 == sha256_hex
                same_doi = bool(
                    check_doi
                    and existing.doi
                    and normalize_doi_string(existing.doi) == check_doi
                )
                if same_sha or same_doi:
                    if existing.inclusion_status == "excluded_pending_review":
                        raise LiteratureUploadValidationError(
                            f"该文献（{existing.source_id}）在当前领域清单中已被标记为候选排除待复核（excluded_pending_review），不可直接用于取证。"
                        )
                    if existing.inclusion_status == "included":
                        return {
                            "ok": True,
                            "deduplicated": True,
                            "upload_status": "unreadable_scan"
                            if not existing.readable
                            else "included",
                            "readable": existing.readable,
                            "warning": existing.unreadable_reason,
                            "block_count": 0,
                            "entry": serialize_manifest_entry_for_api(
                                existing, corpus_dir=corpus_dir
                            ),
                        }
            return None

        pre_hit = _check_manifest_conflicts(norm_doi_in, (code_number or "").strip() or None)
        if pre_hit is not None:
            return pre_hit

        safe_stem = (
            re.sub(r"[^A-Za-z0-9._-]+", "_", Path(raw_fname).stem).strip("._-")[:48]
            or "paper"
        )
        corpus_root = corpus_dir.resolve()
        uploaded_domain_dir = (corpus_root / "uploaded" / did).resolve()
        _assert_not_in_raw_corpus(uploaded_domain_dir / "probe", corpus_root)
        uploaded_domain_dir.mkdir(parents=True, exist_ok=True)

        dst_raw_path = (
            uploaded_domain_dir / f"{source_id}_{safe_stem}{canonical_ext}"
        ).resolve()
        _assert_not_in_raw_corpus(dst_raw_path, corpus_root)
        dst_raw_path.write_bytes(final_bytes)
        corpus_rel_path = dst_raw_path.relative_to(corpus_root).as_posix()

        data_real = data_dir.resolve()
        ddir = domain_dir(data_real, did)
        parsed_dir = (ddir / "parsed").resolve()

        warning_msg: str | None = None
        block_count = 0
        parsed_rel_path: str | None = None
        readable = True
        unreadable_reason: str | None = None

        if expected_fmt == "xml":
            x_doi, x_pmc, x_title = extract_jats_metadata_safe(dst_raw_path)
            effective_doi = norm_doi_in or normalize_doi_string(x_doi)
            effective_pmc = normalize_pmcid(x_pmc)
            effective_code_num = (
                (code_number or "").strip() or effective_pmc or effective_doi or source_id
            )
            try:
                post_hit = _check_manifest_conflicts(effective_doi, effective_code_num)
            except LiteratureUploadValidationError:
                dst_raw_path.unlink(missing_ok=True)
                raise
            if post_hit is not None:
                dst_raw_path.unlink(missing_ok=True)
                return post_hit

            md_text, doc_title = parse_jats_xml_to_markdown(
                dst_raw_path,
                title_hint=(title or "").strip() or x_title or Path(raw_fname).stem,
            )
            parsed_doc = parse_structured_markdown(md_text, source_id=source_id)
            if not parsed_doc.blocks:
                dst_raw_path.unlink(missing_ok=True)
                raise LiteratureUploadValidationError(
                    "上传的 XML 未解析出任何有效 JATS 章节段落块，请上传包含完整 <body> 或 <abstract> 的 JATS XML 文献。"
                )
            parsed_dir.mkdir(parents=True, exist_ok=True)
            parsed_file = parsed_dir / f"{source_id}.md"
            parsed_file.write_text(md_text, encoding="utf-8")
            parsed_rel_path = parsed_file.relative_to(data_real).as_posix()
            block_count = len(parsed_doc.blocks)
            reading_status = f"网页上传 JATS XML 并完成解析（共 {block_count} 段）"
            upload_status = "included"
        else:
            effective_doi = norm_doi_in
            doc_title = (title or "").strip() or Path(raw_fname).stem
            pdf_res = parse_pdf_to_markdown(dst_raw_path, title_hint=doc_title)
            effective_code_num = (
                (code_number or "").strip() or effective_doi or source_id
            )
            if not pdf_res.readable or not pdf_res.markdown:
                readable = False
                unreadable_reason = (
                    pdf_res.unreadable_reason
                    or "检测到扫描件或无可读文本层 PDF（unreadable_scan），无法提取逐字引文。"
                )
                warning_msg = (
                    f"已归档原版 PDF 但标记为 unreadable_scan：{unreadable_reason} "
                    "该文献可在阅读抽屉中预览原版 PDF，但不可作为建本体逐字引文来源，建议补充上传文本型 PDF 或 JATS XML。"
                )
                reading_status = "扫描件无文本层（unreadable_scan），仅支持原版 PDF 预览"
                upload_status = "unreadable_scan"
            else:
                parsed_doc = parse_structured_markdown(
                    pdf_res.markdown, source_id=source_id
                )
                parsed_dir.mkdir(parents=True, exist_ok=True)
                parsed_file = parsed_dir / f"{source_id}.md"
                parsed_file.write_text(pdf_res.markdown, encoding="utf-8")
                parsed_rel_path = parsed_file.relative_to(data_real).as_posix()
                block_count = len(parsed_doc.blocks)
                reading_status = (
                    f"网页上传 PDF 并完成分段解析（共 {pdf_res.page_count} 页，{block_count} 段）"
                )
                upload_status = "included"

        new_entry = LiteratureManifestEntry(
            source_id=source_id,
            code_number=str(effective_code_num),
            doi=effective_doi,
            inclusion_status="included",
            sha256=sha256_hex,
            corpus_rel_path=corpus_rel_path,
            pdf_rel_path=corpus_rel_path if expected_fmt == "pdf" else None,
            parsed_rel_path=parsed_rel_path,
            title=doc_title,
            kind="research_article",
            reading_status=reading_status,
            readable=readable,
            unreadable_reason=unreadable_reason,
        )
        manifest.entries.append(new_entry)
        manifest.generated_at = utc_now_iso()
        _recompute_manifest_summary(manifest)
        write_literature_manifest(data_real, did, manifest)

        return {
            "ok": True,
            "deduplicated": False,
            "upload_status": upload_status,
            "readable": readable,
            "warning": warning_msg,
            "block_count": block_count,
            "entry": serialize_manifest_entry_for_api(new_entry, corpus_dir=corpus_dir),
        }


def stage_session_uploaded_literature(
    *,
    data_dir: Path,
    domain_id: str,
    baseline_version: str,
    session_dir: Path,
    host_vault_dir: Path,
    filename: str,
    content: bytes,
    doi: str | None = None,
    title: str | None = None,
    code_number: str | None = None,
    max_upload_bytes: int = MAX_LITERATURE_UPLOAD_BYTES,
) -> dict[str, Any]:
    """Validate and stage an uploaded PDF/JATS XML paper inside a private session vault without mutating public `domains/`."""
    raw_fname, expected_fmt, canonical_ext, final_bytes = (
        _validate_and_normalize_upload_bytes(
            filename=filename,
            content=content,
            max_upload_bytes=max_upload_bytes,
        )
    )
    sha256_hex = hashlib.sha256(final_bytes).hexdigest()
    source_id = validate_safe_source_id(f"UP_{sha256_hex[:10]}")
    norm_doi_in = normalize_doi_string(doi)

    clean_did = (domain_id or "").strip()
    dom_manifest = (
        read_literature_manifest(data_dir, validate_domain_slug(clean_did))
        if clean_did
        else None
    )

    def _reject_if_excluded(check_doi: str | None, check_code_num: str | None) -> None:
        if dom_manifest is None:
            return
        excl = dom_manifest.find_excluded_entry(doi=check_doi, code_number=check_code_num)
        if excl is not None:
            raise LiteratureUploadValidationError(
                f"该文献（{excl.source_id}，DOI={excl.doi or check_doi}）在当前领域清单中处于候选排除待复核（excluded_pending_review），禁止绕过排除清单上传。"
            )

    _reject_if_excluded(norm_doi_in, (code_number or "").strip() or None)

    safe_stem = (
        re.sub(r"[^A-Za-z0-9._-]+", "_", Path(raw_fname).stem).strip("._-")[:48]
        or "paper"
    )
    raw_vault_rel = f"raw_fetched/{source_id}_{safe_stem}{canonical_ext}"
    dst_raw_path = safe_write_bytes_no_symlink(host_vault_dir, raw_vault_rel, final_bytes)

    warning_msg: str | None = None
    block_count = 0
    parsed_rel_path: str | None = None
    readable = True
    unreadable_reason: str | None = None

    if expected_fmt == "xml":
        x_doi, x_pmc, x_title = extract_jats_metadata_safe(dst_raw_path)
        effective_doi = norm_doi_in or normalize_doi_string(x_doi)
        effective_pmc = normalize_pmcid(x_pmc)
        effective_code_num = (
            (code_number or "").strip() or effective_pmc or effective_doi or source_id
        )
        try:
            _reject_if_excluded(effective_doi, effective_code_num)
        except LiteratureUploadValidationError:
            dst_raw_path.unlink(missing_ok=True)
            raise

        md_text, doc_title = parse_jats_xml_to_markdown(
            dst_raw_path,
            title_hint=(title or "").strip() or x_title or Path(raw_fname).stem,
        )
        parsed_doc = parse_structured_markdown(md_text, source_id=source_id)
        if not parsed_doc.blocks:
            dst_raw_path.unlink(missing_ok=True)
            raise LiteratureUploadValidationError(
                "上传的 XML 未解析出任何有效 JATS 章节段落块，请上传包含完整 <body> 或 <abstract> 的 JATS XML 文献。"
            )
        parsed_rel_path = f"papers/{source_id}.md"
        md_bytes = md_text.encode("utf-8")
        for rel_md in (parsed_rel_path, f"sources/{source_id}.md"):
            safe_write_bytes_no_symlink(host_vault_dir, rel_md, md_bytes)
            safe_write_bytes_no_symlink(session_dir, rel_md, md_bytes)
        block_count = len(parsed_doc.blocks)
        reading_status = f"会话上传 JATS XML 并完成解析（共 {block_count} 段）"
        upload_status = "included"
    else:
        effective_doi = norm_doi_in
        doc_title = (title or "").strip() or Path(raw_fname).stem
        pdf_res = parse_pdf_to_markdown(dst_raw_path, title_hint=doc_title)
        effective_code_num = (code_number or "").strip() or effective_doi or source_id
        if not pdf_res.readable or not pdf_res.markdown:
            readable = False
            unreadable_reason = (
                pdf_res.unreadable_reason
                or "检测到扫描件或无可读文本层 PDF（unreadable_scan），无法提取逐字引文。"
            )
            warning_msg = (
                f"已在会话材料箱保留原版 PDF 但标记为 unreadable_scan：{unreadable_reason} "
                "该文献可在阅读抽屉中预览原版 PDF，但不可作为建本体逐字引文来源。"
            )
            reading_status = "扫描件无文本层（unreadable_scan），仅支持原版 PDF 预览"
            upload_status = "unreadable_scan"
        else:
            parsed_doc = parse_structured_markdown(pdf_res.markdown, source_id=source_id)
            parsed_rel_path = f"papers/{source_id}.md"
            md_bytes = pdf_res.markdown.encode("utf-8")
            for rel_md in (parsed_rel_path, f"sources/{source_id}.md"):
                safe_write_bytes_no_symlink(host_vault_dir, rel_md, md_bytes)
                safe_write_bytes_no_symlink(session_dir, rel_md, md_bytes)
            block_count = len(parsed_doc.blocks)
            reading_status = f"会话上传 PDF 并完成分段解析（共 {pdf_res.page_count} 页，{block_count} 段）"
            upload_status = "included"

    new_entry = LiteratureManifestEntry(
        source_id=source_id,
        code_number=str(effective_code_num),
        doi=effective_doi,
        inclusion_status="included",
        sha256=sha256_hex,
        corpus_rel_path=raw_vault_rel,
        pdf_rel_path=raw_vault_rel if expected_fmt == "pdf" else None,
        parsed_rel_path=parsed_rel_path,
        title=doc_title,
        kind="research_article",
        reading_status=reading_status,
        readable=readable,
        unreadable_reason=unreadable_reason,
    )

    vault_mpath = resolve_contained_no_symlink(
        host_vault_dir, "literature-manifest.json", must_exist=False
    )
    if vault_mpath.is_file():
        vault_manifest = LiteratureAlignmentManifest.model_validate_json(
            vault_mpath.read_text(encoding="utf-8")
        )
    else:
        vault_manifest = LiteratureAlignmentManifest(
            domain_id=clean_did or "pending_cold_start",
            baseline_version=baseline_version or "0.0.0",
            generated_at=utc_now_iso(),
            summary={
                "included": 0,
                "excluded_pending_review": 0,
                "unaligned": 0,
                "unreadable_scan": 0,
            },
            entries=[],
        )

    deduplicated = False
    replaced = False
    for idx, ex in enumerate(vault_manifest.entries):
        if ex.source_id == source_id or (ex.sha256 and ex.sha256 == sha256_hex):
            vault_manifest.entries[idx] = new_entry
            deduplicated = True
            replaced = True
            break
    if not replaced:
        vault_manifest.entries.append(new_entry)

    vault_manifest.generated_at = utc_now_iso()
    _recompute_manifest_summary(vault_manifest)
    manifest_bytes = (
        json.dumps(vault_manifest.model_dump(mode="json"), ensure_ascii=False, indent=2)
        + "\n"
    ).encode("utf-8")
    safe_write_bytes_no_symlink(host_vault_dir, "literature-manifest.json", manifest_bytes)
    safe_write_bytes_no_symlink(session_dir, "literature-manifest.json", manifest_bytes)

    return {
        "ok": True,
        "deduplicated": deduplicated,
        "upload_status": upload_status,
        "readable": readable,
        "warning": warning_msg,
        "block_count": block_count,
        "entry": serialize_manifest_entry_for_api(new_entry, corpus_dir=host_vault_dir),
    }


def archive_cited_workspace_papers(
    *,
    workspace_dir: Path,
    cited_source_ids: set[str],
    data_dir: Path,
    corpus_dir: Path,
    domain_id: str,
    baseline_version: str,
) -> list[dict[str, Any]]:
    """Archive OA papers fetched during a FreeHand run and actually cited in the draft into shared corpus + domain manifest."""
    did = validate_domain_slug(domain_id)
    if not cited_source_ids:
        return []
    try:
        ws_manifest_path = resolve_contained_no_symlink(
            workspace_dir, "literature-manifest.json", must_exist=False
        )
    except UnsafeWorkspacePathError:
        return []
    if not ws_manifest_path.is_file():
        return []

    ws_manifest = LiteratureAlignmentManifest.model_validate_json(
        ws_manifest_path.read_text(encoding="utf-8")
    )

    with _domain_manifest_lock(data_dir, did):
        domain_manifest = _load_or_init_domain_manifest(data_dir, did)
        if baseline_version and domain_manifest.baseline_version == "0.0.0":
            domain_manifest.baseline_version = baseline_version

        corpus_root = corpus_dir.resolve()
        uploaded_domain_dir = (corpus_root / "uploaded" / did).resolve()
        _assert_not_in_raw_corpus(uploaded_domain_dir / "probe", corpus_root)
        uploaded_domain_dir.mkdir(parents=True, exist_ok=True)

        data_real = data_dir.resolve()
        parsed_dst_dir = (domain_dir(data_real, did) / "parsed").resolve()
        parsed_dst_dir.mkdir(parents=True, exist_ok=True)

        existing_by_sid = domain_manifest.entry_by_source_id_map()
        existing_shas = {e.sha256 for e in domain_manifest.entries if e.sha256}
        existing_dois = {
            normalize_doi_string(e.doi)
            for e in domain_manifest.entries
            if e.doi and normalize_doi_string(e.doi)
        }
        archived: list[dict[str, Any]] = []
        changed = False

        for ent in ws_manifest.entries:
            if ent.source_id not in cited_source_ids or ent.source_id == "S0":
                continue
            try:
                safe_sid = validate_safe_source_id(ent.source_id)
            except UnsafeWorkspacePathError:
                continue

            norm_ent_doi = normalize_doi_string(ent.doi)
            if (
                domain_manifest.find_excluded_entry(
                    doi=norm_ent_doi, code_number=ent.code_number
                )
                is not None
            ):
                continue
            if (
                safe_sid in existing_by_sid
                or (ent.sha256 and ent.sha256 in existing_shas)
                or (norm_ent_doi and norm_ent_doi in existing_dois)
            ):
                continue
            if not ent.corpus_rel_path or not ent.parsed_rel_path:
                continue

            try:
                ws_raw_file = resolve_contained_no_symlink(
                    workspace_dir, ent.corpus_rel_path, must_exist=True
                )
                ws_parsed_file = resolve_contained_no_symlink(
                    workspace_dir, ent.parsed_rel_path, must_exist=True
                )
            except (UnsafeWorkspacePathError, FileNotFoundError):
                continue
            if not ws_raw_file.is_file() or not ws_parsed_file.is_file():
                continue

            safe_name = (
                re.sub(r"[^A-Za-z0-9._-]+", "_", ws_raw_file.name).strip("._-")
                or f"{safe_sid}.xml"
            )
            if not safe_name.startswith(safe_sid):
                safe_name = f"{safe_sid}_{safe_name}"
            dst_raw = (uploaded_domain_dir / safe_name).resolve()
            _assert_not_in_raw_corpus(dst_raw, corpus_root)
            shutil.copyfile(ws_raw_file, dst_raw)
            new_corpus_rel = dst_raw.relative_to(corpus_root).as_posix()

            dst_md = (parsed_dst_dir / f"{safe_sid}.md").resolve()
            if not dst_md.is_relative_to(parsed_dst_dir):
                continue
            shutil.copyfile(ws_parsed_file, dst_md)
            new_parsed_rel = dst_md.relative_to(data_real).as_posix()

            is_pdf = dst_raw.suffix.lower() == ".pdf"
            archived_entry = ent.model_copy(
                update={
                    "source_id": safe_sid,
                    "doi": norm_ent_doi or ent.doi,
                    "inclusion_status": "included",
                    "corpus_rel_path": new_corpus_rel,
                    "pdf_rel_path": new_corpus_rel if is_pdf else None,
                    "parsed_rel_path": new_parsed_rel,
                    "readable": True,
                    "reading_status": "在线抽取白名单拉取并通过逐字引文核验归档入库",
                }
            )
            domain_manifest.entries.append(archived_entry)
            existing_by_sid[archived_entry.source_id] = archived_entry
            if archived_entry.sha256:
                existing_shas.add(archived_entry.sha256)
            if norm_ent_doi:
                existing_dois.add(norm_ent_doi)
            archived.append(
                serialize_manifest_entry_for_api(archived_entry, corpus_dir=corpus_dir)
            )
            changed = True

        if changed:
            domain_manifest.generated_at = utc_now_iso()
            _recompute_manifest_summary(domain_manifest)
            write_literature_manifest(data_real, did, domain_manifest)

        return archived
