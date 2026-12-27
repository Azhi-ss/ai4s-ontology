"""Multi-format file staging for ontology-building sessions (keeps `literature_service.py` under 799 lines)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from workbench.extraction.attachment_parser import (
    AttachmentTooLargeError,
    AttachmentValidationError,
    parse_agent_attachment,
)
from workbench.extraction.literature_service import (
    LiteratureUploadTooLargeError,
    LiteratureUploadValidationError,
    serialize_manifest_entry_for_api,
    stage_session_uploaded_literature,
)
from workbench.extraction.path_safety import (
    resolve_contained_no_symlink,
    safe_write_bytes_no_symlink,
    validate_safe_source_id,
    write_parsed_paper_markdown,
)
from workbench.governance.store import utc_now_iso
from workbench.meta_schema.models import LiteratureAlignmentManifest, LiteratureManifestEntry


def _mirror_to_session_uploads(
    *,
    session_dir: Path,
    source_id: str,
    safe_stem: str,
    ext: str,
    raw_bytes: bytes,
    parsed_md: str,
) -> dict[str, str]:
    """Write raw & parsed searchable text copies into `session_dir/uploads/` for FreeHand inspection."""
    raw_rel = f"uploads/{source_id}_{safe_stem}{ext}"
    safe_write_bytes_no_symlink(session_dir, raw_rel, raw_bytes)
    out = {"raw_rel_path": raw_rel, "parsed_rel_path": ""}
    if parsed_md.strip():
        parsed_rel = f"uploads/{source_id}.parsed.md"
        safe_write_bytes_no_symlink(session_dir, parsed_rel, parsed_md.encode("utf-8"))
        out["parsed_rel_path"] = parsed_rel
    return out


def stage_session_uploaded_file(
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
) -> dict[str, Any]:
    """Stage PDF/XML via formal literature pipeline, or MD/TXT/CSV/JSON/HTML/DOCX via general parser."""
    ext = Path((filename or "").strip()).suffix.lower()
    if ext == ".pdf":
        up_res = stage_session_uploaded_literature(
            data_dir=data_dir,
            domain_id=domain_id,
            baseline_version=baseline_version,
            session_dir=session_dir,
            host_vault_dir=host_vault_dir,
            filename=filename,
            content=content,
            doi=doi,
            title=title,
            code_number=code_number,
        )
        sid = str(up_res["entry"]["source_id"])
        parsed_path = session_dir / "papers" / f"{sid}.md"
        parsed_md = parsed_path.read_text(encoding="utf-8", errors="replace") if parsed_path.is_file() else ""
        safe_stem = Path(str(up_res["entry"].get("corpus_rel_path") or sid)).stem
        up_paths = _mirror_to_session_uploads(
            session_dir=session_dir,
            source_id=sid,
            safe_stem=safe_stem[:40],
            ext=".pdf",
            raw_bytes=content,
            parsed_md=parsed_md,
        )
        return {**up_res, "upload_paths": up_paths, "byte_size": len(content)}

    if ext in (".xml", ".nxml"):
        try:
            up_res = stage_session_uploaded_literature(
                data_dir=data_dir,
                domain_id=domain_id,
                baseline_version=baseline_version,
                session_dir=session_dir,
                host_vault_dir=host_vault_dir,
                filename=filename,
                content=content,
                doi=doi,
                title=title,
                code_number=code_number,
            )
            sid = str(up_res["entry"]["source_id"])
            parsed_path = session_dir / "papers" / f"{sid}.md"
            parsed_md = parsed_path.read_text(encoding="utf-8", errors="replace") if parsed_path.is_file() else ""
            up_paths = _mirror_to_session_uploads(
                session_dir=session_dir,
                source_id=sid,
                safe_stem=sid,
                ext=".xml",
                raw_bytes=content,
                parsed_md=parsed_md,
            )
            return {**up_res, "upload_paths": up_paths, "byte_size": len(content)}
        except LiteratureUploadValidationError as exc:
            # Allow generic (non-JATS) XML to fall through to general text parser,
            # while still propagating excluded-list, DTD/ENTITY XXE, or path-traversal errors.
            msg = str(exc)
            if any(k in msg for k in ("excluded_pending_review", "路径", "非法", "DTD", "ENTITY", "受禁")):
                raise

    try:
        parsed = parse_agent_attachment(filename=filename, content=content)
    except AttachmentTooLargeError as exc:
        raise LiteratureUploadTooLargeError(str(exc)) from exc
    except AttachmentValidationError as exc:
        raise LiteratureUploadValidationError(str(exc)) from exc

    sha256_hex = hashlib.sha256(content).hexdigest()
    source_id = validate_safe_source_id(f"UP_{sha256_hex[:10]}")
    raw_vault_rel = f"raw_fetched/{source_id}_{parsed.safe_stem}{parsed.ext}"
    safe_write_bytes_no_symlink(host_vault_dir, raw_vault_rel, content)

    parsed_rel_path: str | None = None
    if parsed.readable and parsed.markdown_text:
        parsed_rel_path = write_parsed_paper_markdown(
            (host_vault_dir, session_dir), source_id, parsed.markdown_text
        )

    up_paths = _mirror_to_session_uploads(
        session_dir=session_dir,
        source_id=source_id,
        safe_stem=parsed.safe_stem,
        ext=parsed.ext,
        raw_bytes=content,
        parsed_md=parsed.markdown_text,
    )

    doc_title = (title or "").strip() or parsed.display_name
    new_entry = LiteratureManifestEntry(
        source_id=source_id,
        code_number=(code_number or "").strip() or source_id,
        doi=(doi or "").strip() or None,
        inclusion_status="included",
        sha256=sha256_hex,
        corpus_rel_path=raw_vault_rel,
        pdf_rel_path=None,
        parsed_rel_path=parsed_rel_path,
        title=doc_title,
        kind="research_article",
        reading_status=f"会话上传 {parsed.format_badge} 文件并完成分段解析（共 {parsed.block_count} 段）",
        readable=parsed.readable,
        unreadable_reason=parsed.warning,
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
            domain_id=(domain_id or "").strip() or "pending_cold_start",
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
    vault_manifest.summary = {
        "included": sum(1 for e in vault_manifest.entries if e.inclusion_status == "included"),
        "excluded_pending_review": sum(
            1 for e in vault_manifest.entries if e.inclusion_status == "excluded_pending_review"
        ),
        "unaligned": len(vault_manifest.unaligned_sources),
        "unreadable_scan": sum(
            1 for e in vault_manifest.entries if e.inclusion_status == "included" and not e.readable
        ),
    }
    manifest_bytes = (
        json.dumps(vault_manifest.model_dump(mode="json"), ensure_ascii=False, indent=2) + "\n"
    ).encode("utf-8")
    safe_write_bytes_no_symlink(host_vault_dir, "literature-manifest.json", manifest_bytes)
    safe_write_bytes_no_symlink(session_dir, "literature-manifest.json", manifest_bytes)

    entry_api = serialize_manifest_entry_for_api(new_entry, corpus_dir=host_vault_dir)
    entry_api["source_format"] = parsed.format_badge
    return {
        "ok": True,
        "deduplicated": deduplicated,
        "upload_status": "included" if parsed.readable else "unreadable_scan",
        "readable": parsed.readable,
        "warning": parsed.warning,
        "block_count": parsed.block_count,
        "char_count": parsed.char_count,
        "byte_size": parsed.byte_size,
        "preview_snippet": parsed.preview_snippet,
        "upload_paths": up_paths,
        "entry": entry_api,
    }


def format_builder_uploaded_files_context(session_dir: Path, materials: list[dict[str, Any]]) -> str:
    """Build concise per-turn context block listing uploaded files available inside the sandbox."""
    uploaded_mats = [
        m for m in (materials or []) if isinstance(m, dict) and m.get("origin") == "uploaded"
    ]
    if not uploaded_mats:
        return ""
    lines = ["[本会话已上传文件清单（沙箱内可直接检索阅读）]"]
    for m in uploaded_mats[:12]:
        sid = str(m.get("source_id") or "")
        title = str(m.get("title") or sid)
        fmt = str(m.get("format") or "file").upper()
        blocks = int(m.get("block_count") or 0)
        parsed_rel = f"papers/{sid}.md" if (session_dir / "papers" / f"{sid}.md").is_file() else ""
        up_parsed = f"uploads/{sid}.parsed.md" if (session_dir / "uploads" / f"{sid}.parsed.md").is_file() else ""
        path_hint = parsed_rel or up_parsed or "uploads/"
        preview = str(m.get("preview_snippet") or "").strip().replace("\n", " ")[:120]
        extra = f" | 摘要：{preview}" if preview else ""
        lines.append(f"- `{sid}` 《{title}》 [{fmt} · {blocks} 段] 路径：`{path_hint}`{extra}")
    return "\n".join(lines)
