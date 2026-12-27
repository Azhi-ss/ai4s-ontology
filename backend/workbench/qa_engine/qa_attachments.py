"""Per-owner, per-session QA file attachment storage, read-only sandbox sync, search, and citation verification."""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import shutil
import threading
import time
from typing import Any

from workbench.extraction.attachment_parser import (
    AttachmentTooLargeError,
    AttachmentValidationError,
    parse_agent_attachment,
)
from workbench.meta_schema.verbatim_matcher import (
    VerbatimAmbiguityError,
    locate_quote_in_document,
    parse_structured_markdown,
)
from workbench.qa_engine.citation_helpers import expand_quote_to_sentence_bounds
from workbench.qa_engine.literature_locator import _build_structured_blocks_and_toc

_OWNER_SLUG_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
_QA_SESSION_ID_RE = re.compile(r"^[A-Za-z0-9_-]{4,64}$")
_ATT_ID_RE = re.compile(r"^UPL_[A-Fa-f0-9]{8,16}$")
_DRAFT_SWEEP_INTERVAL_S = 600.0
_DRAFT_SWEEP_LOCK = threading.Lock()
_LAST_DRAFT_SWEEP_AT: dict[str, float] = {}


def qa_uploads_root(data_dir: Path) -> Path:
    root = data_dir.resolve() / ".workbench" / "qa_uploads"
    root.mkdir(parents=True, exist_ok=True)
    return root


def validate_owner_slug(owner_key: str) -> str:
    clean = (owner_key or "").strip().lower() or "local"
    if not _OWNER_SLUG_RE.fullmatch(clean) or ".." in clean or "/" in clean or "\\" in clean:
        raise ValueError(f"非法账户标识：{owner_key!r}")
    return clean


def validate_qa_attachment_session_id(qa_session_id: str) -> str:
    clean = (qa_session_id or "").strip()
    if not _QA_SESSION_ID_RE.fullmatch(clean) or ".." in clean or "/" in clean or "\\" in clean:
        raise ValueError(f"非法问答会话 ID：{qa_session_id!r}")
    return clean


def validate_attachment_id(attachment_id: str) -> str:
    clean = (attachment_id or "").strip()
    if not _ATT_ID_RE.fullmatch(clean):
        raise ValueError(f"非法附件 ID：{attachment_id!r}")
    return clean


def get_qa_attachments_dir(
    data_dir: Path,
    owner_key: str,
    qa_session_id: str,
    *,
    create: bool = False,
) -> Path:
    owner = validate_owner_slug(owner_key)
    sid = validate_qa_attachment_session_id(qa_session_id)
    root = qa_uploads_root(data_dir).resolve()
    target = (root / owner / sid).resolve()
    target.relative_to(root)  # raises ValueError if outside root
    if create:
        (target / "raw").mkdir(parents=True, exist_ok=True)
        (target / "parsed").mkdir(parents=True, exist_ok=True)
    return target


def _read_index(att_dir: Path) -> list[dict[str, Any]]:
    idx_path = att_dir / "index.json"
    if not idx_path.is_file():
        return []
    try:
        raw = json.loads(idx_path.read_text(encoding="utf-8"))
        return [x for x in raw if isinstance(x, dict)] if isinstance(raw, list) else []
    except Exception:
        return []


def _write_index(att_dir: Path, items: list[dict[str, Any]]) -> None:
    att_dir.mkdir(parents=True, exist_ok=True)
    idx_path = att_dir / "index.json"
    tmp = att_dir / ".index.json.tmp"
    tmp.write_text(json.dumps(items, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(idx_path)


def sweep_stale_draft_qa_attachments(
    data_dir: Path,
    *,
    max_age_seconds: float = 12 * 3600.0,
    now_ts: float | None = None,
) -> int:
    """Purge stale unpromoted `qadraft_*` folders older than `max_age_seconds` across all owners."""
    root = qa_uploads_root(data_dir).resolve()
    now = time.time() if now_ts is None else float(now_ts)
    cutoff = now - max(0.0, float(max_age_seconds))
    removed = 0
    if not root.is_dir():
        return 0
    for owner_dir in sorted(root.iterdir()):
        if not owner_dir.is_dir() or owner_dir.is_symlink():
            continue
        for sess_dir in sorted(owner_dir.iterdir()):
            if not sess_dir.is_dir() or sess_dir.is_symlink():
                continue
            if not sess_dir.name.startswith("qadraft_"):
                continue
            try:
                resolved = sess_dir.resolve()
                resolved.relative_to(root)
                latest_mtime = resolved.stat().st_mtime
                for child in resolved.rglob("*"):
                    try:
                        cm = child.stat().st_mtime
                        if cm > latest_mtime:
                            latest_mtime = cm
                    except OSError:
                        continue
                if latest_mtime <= cutoff:
                    shutil.rmtree(resolved, ignore_errors=True)
                    removed += 1
            except (OSError, ValueError):
                continue
    return removed


def _maybe_lazy_sweep_drafts(data_dir: Path) -> None:
    key = str(data_dir.resolve())
    now = time.monotonic()
    with _DRAFT_SWEEP_LOCK:
        last = _LAST_DRAFT_SWEEP_AT.get(key, 0.0)
        if now - last < _DRAFT_SWEEP_INTERVAL_S:
            return
        _LAST_DRAFT_SWEEP_AT[key] = now
    try:
        sweep_stale_draft_qa_attachments(data_dir)
    except Exception:
        pass


def save_qa_attachment(
    *,
    data_dir: Path,
    owner_key: str,
    qa_session_id: str,
    filename: str,
    content: bytes,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Parse and persist an uploaded attachment under `.workbench/qa_uploads/<owner>/<qa_session_id>/`."""
    _maybe_lazy_sweep_drafts(data_dir)
    att_dir = get_qa_attachments_dir(data_dir, owner_key, qa_session_id, create=True)
    parsed = parse_agent_attachment(filename=filename, content=content)
    sha256_hex = hashlib.sha256(content).hexdigest()
    att_id = f"UPL_{sha256_hex[:10]}"

    raw_rel = f"raw/{att_id}_{parsed.safe_stem}{parsed.ext}"
    (att_dir / raw_rel).write_bytes(content)

    parsed_rel = ""
    if parsed.readable and parsed.markdown_text:
        parsed_rel = f"parsed/{att_id}.md"
        (att_dir / parsed_rel).write_text(parsed.markdown_text, encoding="utf-8")

    record: dict[str, Any] = {
        "attachment_id": att_id,
        "source_id": att_id,
        "filename": parsed.display_name,
        "format": parsed.format_badge,
        "byte_size": parsed.byte_size,
        "char_count": parsed.char_count,
        "block_count": parsed.block_count,
        "readable": parsed.readable,
        "warning": parsed.warning,
        "preview_snippet": parsed.preview_snippet,
        "raw_rel_path": raw_rel,
        "parsed_rel_path": parsed_rel,
        "uploaded_at": datetime.now(timezone.utc).isoformat(),
    }

    items = [x for x in _read_index(att_dir) if x.get("attachment_id") != att_id]
    items.append(record)
    _write_index(att_dir, items)
    return record, items


def list_qa_attachments(data_dir: Path, owner_key: str, qa_session_id: str) -> list[dict[str, Any]]:
    _maybe_lazy_sweep_drafts(data_dir)
    att_dir = get_qa_attachments_dir(data_dir, owner_key, qa_session_id, create=False)
    if not att_dir.is_dir():
        return []
    return _read_index(att_dir)


def delete_qa_attachment(
    data_dir: Path, owner_key: str, qa_session_id: str, attachment_id: str
) -> list[dict[str, Any]]:
    att_id = validate_attachment_id(attachment_id)
    att_dir = get_qa_attachments_dir(data_dir, owner_key, qa_session_id, create=False)
    if not att_dir.is_dir():
        return []
    root = qa_uploads_root(data_dir).resolve()
    att_dir.resolve().relative_to(root)
    items = _read_index(att_dir)
    kept: list[dict[str, Any]] = []
    for item in items:
        if item.get("attachment_id") == att_id:
            for key in ("raw_rel_path", "parsed_rel_path"):
                rel = str(item.get(key) or "").strip()
                if rel:
                    p = (att_dir / rel).resolve()
                    try:
                        p.relative_to(att_dir.resolve())
                        p.unlink(missing_ok=True)
                    except ValueError:
                        pass
        else:
            kept.append(item)
    if kept:
        _write_index(att_dir, kept)
    else:
        shutil.rmtree(att_dir, ignore_errors=True)
    return kept


def delete_all_qa_session_attachments(data_dir: Path, owner_key: str, qa_session_id: str) -> bool:
    """Safely delete `.workbench/qa_uploads/<owner>/<qa_session_id>/` with strict relative_to check."""
    root = qa_uploads_root(data_dir).resolve()
    att_dir = get_qa_attachments_dir(data_dir, owner_key, qa_session_id, create=False).resolve()
    att_dir.relative_to(root)
    if att_dir == root or att_dir.parent == root:
        raise ValueError("拒绝删除根级附件目录")
    if att_dir.exists():
        shutil.rmtree(att_dir)
        return True
    return False


def promote_draft_qa_attachments(
    *,
    data_dir: Path,
    owner_key: str,
    draft_session_id: str,
    target_session_id: str,
) -> list[dict[str, Any]]:
    """Copy/move pre-session draft attachments into the persisted QA session's attachment folder."""
    src_sid = validate_qa_attachment_session_id(draft_session_id)
    dst_sid = validate_qa_attachment_session_id(target_session_id)
    if src_sid == dst_sid:
        return list_qa_attachments(data_dir, owner_key, dst_sid)
    src_dir = get_qa_attachments_dir(data_dir, owner_key, src_sid, create=False)
    if not src_dir.is_dir():
        return list_qa_attachments(data_dir, owner_key, dst_sid)
    src_items = _read_index(src_dir)
    if not src_items:
        return list_qa_attachments(data_dir, owner_key, dst_sid)

    dst_dir = get_qa_attachments_dir(data_dir, owner_key, dst_sid, create=True)
    dst_items = _read_index(dst_dir)
    dst_by_id = {str(x.get("attachment_id")): x for x in dst_items if x.get("attachment_id")}
    for item in src_items:
        aid = str(item.get("attachment_id") or "")
        if not aid:
            continue
        for key in ("raw_rel_path", "parsed_rel_path"):
            rel = str(item.get(key) or "").strip()
            if not rel:
                continue
            src_f = (src_dir / rel).resolve()
            dst_f = (dst_dir / rel).resolve()
            try:
                src_f.relative_to(src_dir.resolve())
                dst_f.relative_to(dst_dir.resolve())
            except ValueError:
                continue
            if src_f.is_file():
                dst_f.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(src_f, dst_f)
        dst_by_id[aid] = item
    merged = list(dst_by_id.values())
    _write_index(dst_dir, merged)
    delete_all_qa_session_attachments(data_dir, owner_key, src_sid)
    return merged


def sync_qa_attachments_to_session_dir(
    *,
    data_dir: Path,
    owner_key: str,
    qa_session_id: str,
    session_dir: Path,
) -> list[dict[str, Any]]:
    """Mirror owner's QA session attachments into `session_dir/uploads/` for read-only sandbox access."""
    items = list_qa_attachments(data_dir, owner_key, qa_session_id)
    uploads_dir = session_dir / "uploads"
    if not items:
        if uploads_dir.exists():
            shutil.rmtree(uploads_dir, ignore_errors=True)
        return []

    src_dir = get_qa_attachments_dir(data_dir, owner_key, qa_session_id, create=False)
    uploads_dir.mkdir(parents=True, exist_ok=True)
    (uploads_dir / "parsed").mkdir(parents=True, exist_ok=True)
    (uploads_dir / "raw").mkdir(parents=True, exist_ok=True)

    synced: list[dict[str, Any]] = []
    for item in items:
        for key in ("raw_rel_path", "parsed_rel_path"):
            rel = str(item.get(key) or "").strip()
            if not rel:
                continue
            src_f = (src_dir / rel).resolve()
            dst_f = (uploads_dir / rel).resolve()
            try:
                src_f.relative_to(src_dir.resolve())
                dst_f.relative_to(uploads_dir.resolve())
            except ValueError:
                continue
            if src_f.is_file():
                dst_f.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(src_f, dst_f)
        synced.append(item)
    _write_index(uploads_dir, synced)
    return synced


def load_session_uploaded_docs(session_dir: Path) -> list[tuple[dict[str, Any], Any, list[dict[str, Any]]]]:
    """Load all synced uploaded attachments in `session_dir/uploads/` as `(meta, ParsedDocument, blocks)`."""
    uploads_dir = session_dir / "uploads"
    if not uploads_dir.is_dir():
        return []
    out: list[tuple[dict[str, Any], Any, list[dict[str, Any]]]] = []
    for item in _read_index(uploads_dir):
        sid = str(item.get("source_id") or item.get("attachment_id") or "").strip()
        rel = str(item.get("parsed_rel_path") or "").strip()
        if not sid or not rel:
            continue
        md_path = (uploads_dir / rel).resolve()
        try:
            md_path.relative_to(uploads_dir.resolve())
        except ValueError:
            continue
        if not md_path.is_file():
            continue
        md_text = md_path.read_text(encoding="utf-8", errors="replace")
        pdoc = parse_structured_markdown(md_text, source_id=sid)
        blocks = _build_structured_blocks_and_toc(pdoc)[0] if pdoc.blocks else []
        out.append((item, pdoc, blocks))
    return out


def format_qa_uploaded_files_context(items: list[dict[str, Any]]) -> str:
    """Format concise prompt context block describing user-uploaded files in this QA session."""
    if not items:
        return ""
    lines = [
        "[本轮对话附带的用户上传文件（只读挂载于 ./uploads/，且已接入 library_read 与 submit_citations 逐字核验）]",
        "若用户提问涉及这些文件，请优先使用 `library_read(action='search', query=...)` 或 `library_read(action='read', source_id='<source_id>')` 检索原文，并可用 `submit_citations` 引用 `source_type='library'` + 对应 `source_id`：",
    ]
    for it in items[:10]:
        sid = str(it.get("source_id") or it.get("attachment_id") or "")
        fname = str(it.get("filename") or sid)
        fmt = str(it.get("format") or "FILE")
        blocks = int(it.get("block_count") or 0)
        parsed_rel = str(it.get("parsed_rel_path") or "")
        preview = str(it.get("preview_snippet") or "").replace("\n", " ")[:120]
        lines.append(
            f"- `source_id={sid}` | 文件名：{fname} [{fmt} · {blocks} 段] | 路径：`uploads/{parsed_rel}`"
            + (f" | 开头摘要：{preview}" if preview else "")
        )
    return "\n".join(lines) + "\n"


def verify_qa_attachment_citation(
    *,
    session_dir: Path,
    item: dict[str, Any],
    ref_num: int,
    primary_domain: str,
    primary_version: str,
) -> dict[str, Any] | None:
    """Verify a citation referencing a user-uploaded QA attachment (`UPL_*`) in `session_dir/uploads/`."""
    raw_sid = str(item.get("source_id") or "").strip()
    if not raw_sid:
        return None
    docs = load_session_uploaded_docs(session_dir)
    if not docs:
        return None

    matched = None
    sid_low = raw_sid.lower()
    for meta, pdoc, blocks in docs:
        msid = str(meta.get("source_id") or meta.get("attachment_id") or "").strip()
        fname = str(meta.get("filename") or "").strip()
        if msid.lower() == sid_low or (fname and fname.lower() == sid_low):
            matched = (meta, pdoc, blocks)
            break
    if matched is None:
        return None

    meta, pdoc, blocks = matched
    canonical_sid = str(meta.get("source_id") or meta.get("attachment_id"))
    title = str(meta.get("filename") or canonical_sid)
    raw_loc = str(item.get("location") or "").strip()
    raw_quote = str(item.get("quote") or "").strip()
    raw_summary = str(item.get("summary") or item.get("snippet") or "").strip()

    quote_kind = "source_summary"
    verified_quote = raw_summary
    resolved_loc = raw_loc or "上传文件"

    if pdoc.blocks and raw_quote:
        candidates_q = [raw_quote]
        stripped = raw_quote.strip("“”\"' ").rstrip("…. ")
        if stripped and stripped != raw_quote and len(stripped) >= 6:
            candidates_q.append(stripped)
        for cq in candidates_q:
            try:
                vm = locate_quote_in_document(pdoc, cq)
            except VerbatimAmbiguityError:
                vm = None
            if vm is not None:
                quote_kind = "verbatim_quote"
                verified_quote = vm.matched_quote
                resolved_loc = vm.location
                for blk in blocks:
                    if blk.get("location") == vm.location:
                        verified_quote = expand_quote_to_sentence_bounds(
                            str(blk.get("text") or ""),
                            verified_quote,
                        )
                        break
                break

    return {
        "ref": ref_num,
        "source_type": "library",
        "citation_type": "literature",
        "code": "",
        "name": title,
        "title": title,
        "source_title": title,
        "kind": "uploaded_attachment",
        "domain_id": primary_domain,
        "version": primary_version,
        "source_id": canonical_sid,
        "canonical_source_id": canonical_sid,
        "doi": None,
        "location": resolved_loc,
        "quote": verified_quote,
        "quote_kind": quote_kind,
        "has_pdf": False,
        "pdf_page": None,
        "has_parsed_text": bool(pdoc.blocks),
        "source_format": str(meta.get("format") or "FILE"),
        "pdf_unavailable_reason": "当前引文来自本会话上传附件",
    }


def read_qa_attachment_for_reader(
    *,
    data_dir: Path,
    owner_key: str,
    qa_session_id: str,
    source_id: str,
    domain_id: str,
    location: str | None = None,
    quote: str | None = None,
    window: int = 40,
    center_block: int | None = None,
    offset: int | None = None,
    limit: int | None = None,
    return_all_blocks: bool = False,
) -> dict[str, Any] | None:
    """Read an owner-scoped QA uploaded attachment (`UPL_*`) in `LiteratureDetailResponse` shape (P1-4)."""
    sid_clean = (source_id or "").strip()
    if not sid_clean:
        return None
    clean_qa_sid = validate_qa_attachment_session_id(qa_session_id)
    candidate_dirs: list[Path] = [
        get_qa_attachments_dir(data_dir, owner_key, clean_qa_sid, create=False),
        (data_dir.resolve() / ".workbench" / "agent_sessions" / clean_qa_sid / "uploads"),
    ]
    att_dir: Path | None = None
    meta: dict[str, Any] | None = None
    for cand_dir in candidate_dirs:
        if not cand_dir.is_dir():
            continue
        found = next(
            (
                it
                for it in _read_index(cand_dir)
                if str(it.get("source_id") or it.get("attachment_id") or "").lower()
                == sid_clean.lower()
            ),
            None,
        )
        if found is not None:
            att_dir = cand_dir
            meta = found
            break
    if meta is None or att_dir is None:
        return None

    canonical_sid = str(meta.get("source_id") or meta.get("attachment_id") or sid_clean)
    title = str(meta.get("filename") or canonical_sid)
    fmt = str(meta.get("format") or "FILE")
    parsed_rel = str(meta.get("parsed_rel_path") or "").strip()
    pdoc = None
    if parsed_rel:
        md_path = (att_dir / parsed_rel).resolve()
        try:
            md_path.relative_to(att_dir.resolve())
            if md_path.is_file():
                pdoc = parse_structured_markdown(
                    md_path.read_text(encoding="utf-8", errors="replace"),
                    source_id=canonical_sid,
                )
        except ValueError:
            pdoc = None

    if pdoc is None or not pdoc.blocks:
        return {
            "domain_id": domain_id,
            "version": "",
            "source_id": canonical_sid,
            "code_number": canonical_sid,
            "alias_source_ids": [],
            "title": title,
            "doi": None,
            "kind": "uploaded_attachment",
            "reading_status": "本会话上传附件（暂无解析文本）",
            "inclusion_status": "included",
            "source_format": fmt,
            "has_pdf": False,
            "pdf_url": None,
            "pdf_page_count": None,
            "pdf_unavailable_reason": "当前引文来自本会话上传附件",
            "readable": False,
            "has_parsed_text": False,
            "unreadable_reason": meta.get("warning"),
            "availability_note": str(meta.get("warning") or "该上传附件暂无可展示文本"),
            "total_blocks": 0,
            "window_start": 0,
            "window_end": 0,
            "has_prev": False,
            "has_next": False,
            "target_block_index": None,
            "target_pdf_page": None,
            "matched_location": None,
            "highlight_quote": None,
            "toc": [],
            "blocks": [],
        }

    all_blocks, toc, max_pdf_page = _build_structured_blocks_and_toc(pdoc)
    target_idx: int | None = None
    highlight_quote: str | None = None
    clean_quote = (quote or "").strip()
    if clean_quote:
        for cq in (clean_quote, clean_quote.strip("“”\"' ").rstrip("…. ")):
            if not cq:
                continue
            try:
                vm = locate_quote_in_document(pdoc, cq)
            except VerbatimAmbiguityError:
                vm = None
            if vm is not None:
                highlight_quote = vm.matched_quote
                for b in all_blocks:
                    if b.get("location") == vm.location:
                        target_idx = int(b["block_index"])
                        break
                if target_idx is not None:
                    break
        if target_idx is None and len(clean_quote) >= 6:
            ql = clean_quote.lower()
            for b in all_blocks:
                if ql in str(b.get("text") or "").lower():
                    target_idx = int(b["block_index"])
                    highlight_quote = clean_quote
                    break

    if target_idx is None and location:
        m_para = re.search(r"¶\s*(\d+)", location)
        if m_para:
            pnum = int(m_para.group(1))
            for b in all_blocks:
                if int(b.get("para_number") or 0) == pnum:
                    target_idx = int(b["block_index"])
                    break

    if target_idx is not None and 0 <= target_idx < len(all_blocks):
        all_blocks[target_idx]["is_target"] = True
        if highlight_quote:
            all_blocks[target_idx]["highlight_quote"] = highlight_quote

    total = len(all_blocks)
    if return_all_blocks:
        w_start, w_end = 0, total
    elif offset is not None:
        w_start = max(0, min(int(offset), total))
        w_end = min(total, w_start + max(1, int(limit or window or 40)))
    else:
        anchor = center_block if center_block is not None else (target_idx if target_idx is not None else 0)
        half = max(1, int(window or 40) // 2)
        w_start = max(0, anchor - half)
        w_end = min(total, w_start + max(1, int(window or 40)))

    return {
        "domain_id": domain_id,
        "version": "",
        "source_id": canonical_sid,
        "code_number": canonical_sid,
        "alias_source_ids": [],
        "title": title,
        "doi": None,
        "kind": "uploaded_attachment",
        "reading_status": f"本会话上传附件（{fmt} · 共 {total} 段）",
        "inclusion_status": "included",
        "source_format": fmt,
        "has_pdf": False,
        "pdf_url": None,
        "pdf_page_count": max_pdf_page,
        "pdf_unavailable_reason": "当前引文来自本会话上传附件",
        "readable": True,
        "has_parsed_text": True,
        "unreadable_reason": None,
        "availability_note": None,
        "total_blocks": total,
        "window_start": w_start,
        "window_end": w_end,
        "has_prev": w_start > 0,
        "has_next": w_end < total,
        "target_block_index": target_idx,
        "target_pdf_page": all_blocks[target_idx]["pdf_page"] if (target_idx is not None and target_idx < total) else None,
        "matched_location": all_blocks[target_idx]["location"] if (target_idx is not None and target_idx < total) else (location or None),
        "highlight_quote": highlight_quote,
        "toc": toc,
        "blocks": all_blocks[w_start:w_end],
    }


__all__ = [
    "AttachmentTooLargeError",
    "AttachmentValidationError",
    "delete_all_qa_session_attachments",
    "delete_qa_attachment",
    "format_qa_uploaded_files_context",
    "get_qa_attachments_dir",
    "list_qa_attachments",
    "load_session_uploaded_docs",
    "promote_draft_qa_attachments",
    "qa_uploads_root",
    "read_qa_attachment_for_reader",
    "save_qa_attachment",
    "sweep_stale_draft_qa_attachments",
    "sync_qa_attachments_to_session_dir",
    "validate_attachment_id",
    "validate_owner_slug",
    "validate_qa_attachment_session_id",
    "verify_qa_attachment_citation",
]
