"""Filesystem session workspace manager (.workbench/sessions/<session_id>/)."""

from __future__ import annotations

import json
import re
import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

_VALID_SESSION_RE = re.compile(r"^[A-Za-z0-9_-]{4,64}$")


def _utc_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def sessions_root(data_dir: Path) -> Path:
    root = data_dir / ".workbench" / "sessions"
    root.mkdir(parents=True, exist_ok=True)
    return root


def validate_session_id(session_id: str) -> str:
    clean = (session_id or "").strip()
    if not _VALID_SESSION_RE.match(clean):
        raise ValueError(f"Invalid session_id: {session_id!r}")
    return clean


def get_session_dir(data_dir: Path, session_id: str) -> Path:
    clean = validate_session_id(session_id)
    return sessions_root(data_dir) / clean


def list_session_draft_files(session_dir: Path) -> list[str]:
    if not session_dir.exists():
        return []
    found: list[str] = []
    for item in sorted(session_dir.glob("*.json")):
        if item.name in {"meta.json", "transcript.json"}:
            continue
        found.append(item.name)
    return found


def create_session(
    data_dir: Path,
    *,
    domain_id: str,
    version: str | None = None,
    title: str | None = None,
    session_id: str | None = None,
) -> dict[str, Any]:
    sid = validate_session_id(session_id or f"chat_{uuid.uuid4().hex[:12]}")
    sdir = get_session_dir(data_dir, sid)
    sdir.mkdir(parents=True, exist_ok=True)
    now = _utc_iso()
    meta_path = sdir / "meta.json"
    transcript_path = sdir / "transcript.json"
    notes_path = sdir / "notes.md"

    if meta_path.exists():
        return get_session(data_dir, sid)

    meta = {
        "session_id": sid,
        "title": (title or "").strip() or "新对话",
        "domain_id": domain_id,
        "version": version or "",
        "created_at": now,
        "updated_at": now,
        "last_context_pct": 0.0,
        "message_count": 0,
    }
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    transcript_path.write_text("[]\n", encoding="utf-8")
    if not notes_path.exists():
        notes_path.write_text("# Session Notes\n\n", encoding="utf-8")
    return {**meta, "messages": [], "draft_files": []}


def read_transcript(session_dir: Path) -> list[dict[str, Any]]:
    tpath = session_dir / "transcript.json"
    if not tpath.is_file():
        return []
    try:
        raw = json.loads(tpath.read_text(encoding="utf-8"))
        return raw if isinstance(raw, list) else []
    except Exception:
        return []


def read_session_meta(session_dir: Path) -> dict[str, Any]:
    mpath = session_dir / "meta.json"
    if not mpath.is_file():
        return {}
    try:
        raw = json.loads(mpath.read_text(encoding="utf-8"))
        return raw if isinstance(raw, dict) else {}
    except Exception:
        return {}


def list_sessions(data_dir: Path, domain_id: str | None = None) -> list[dict[str, Any]]:
    root = sessions_root(data_dir)
    rows: list[dict[str, Any]] = []
    for entry in sorted(root.iterdir()):
        if not entry.is_dir():
            continue
        meta = read_session_meta(entry)
        if not meta:
            continue
        if domain_id and meta.get("domain_id") != domain_id:
            continue
        meta["draft_files"] = list_session_draft_files(entry)
        rows.append(meta)
    rows.sort(key=lambda r: str(r.get("updated_at") or ""), reverse=True)
    return rows


def get_session(data_dir: Path, session_id: str) -> dict[str, Any]:
    sdir = get_session_dir(data_dir, session_id)
    if not (sdir / "meta.json").is_file():
        raise FileNotFoundError(f"Session not found: {session_id}")
    meta = read_session_meta(sdir)
    messages = read_transcript(sdir)
    notes = ""
    npath = sdir / "notes.md"
    if npath.is_file():
        notes = npath.read_text(encoding="utf-8")
    return {
        **meta,
        "messages": messages,
        "notes": notes,
        "draft_files": list_session_draft_files(sdir),
    }


def save_session_turn(
    data_dir: Path,
    session_id: str,
    *,
    domain_id: str,
    version: str,
    user_text: str,
    assistant_record: dict[str, Any],
    context_used_pct: float,
) -> dict[str, Any]:
    sdir = get_session_dir(data_dir, session_id)
    if not (sdir / "meta.json").is_file():
        create_session(
            data_dir,
            domain_id=domain_id,
            version=version,
            title=user_text[:28],
            session_id=session_id,
        )
    meta = read_session_meta(sdir)
    transcript = read_transcript(sdir)
    now = _utc_iso()

    if not transcript or (meta.get("title") in {"", "新对话"}):
        meta["title"] = user_text.strip().splitlines()[0][:28] or "新对话"

    transcript.append(
        {
            "id": f"u_{int(datetime.now(timezone.utc).timestamp() * 1000)}",
            "role": "user",
            "content": user_text,
            "created_at": now,
        }
    )
    transcript.append({**assistant_record, "role": "assistant", "created_at": now})

    (sdir / "transcript.json").write_text(
        json.dumps(transcript, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    meta["domain_id"] = domain_id
    meta["version"] = version
    meta["updated_at"] = now
    meta["last_context_pct"] = round(context_used_pct, 1)
    meta["message_count"] = len(transcript)
    (sdir / "meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return {**meta, "draft_files": list_session_draft_files(sdir)}


def delete_session(data_dir: Path, session_id: str) -> None:
    sdir = get_session_dir(data_dir, session_id)
    if sdir.exists():
        shutil.rmtree(sdir)
