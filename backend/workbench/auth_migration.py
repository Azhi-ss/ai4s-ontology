"""Idempotent ownership migration for legacy blank/anonymous sessions when team auth is enabled (P1-2)."""

from __future__ import annotations

import json
from pathlib import Path
import shutil
import threading

from workbench.auth import list_users
from workbench.extraction.session_store import ensure_extraction_session_tables
from workbench.governance.state_db import get_db_connection
from workbench.qa_engine.qa_attachments import get_qa_attachments_dir, qa_uploads_root
from workbench.qa_engine.sessions import (
    _SESSION_META_LOCK,
    _atomic_write_text,
    sessions_root,
)

_LEGACY_OWNERS = frozenset({"", "anonymous"})
_MIGRATION_LOCK = threading.Lock()


def _resolve_primary_owner(data_dir: Path) -> tuple[str, str] | None:
    """Return `(username, display_name)` of the primary active admin (fallback: first active user)."""
    users = [u for u in list_users(data_dir) if u.is_active]
    if not users:
        return None
    # `list_users` already orders active admins first by created_at ASC
    primary = users[0]
    return primary.username, primary.display_name


def claim_legacy_unowned_sessions(data_dir: Path) -> dict[str, int]:
    """Idempotently assign legacy `created_by IN ('', 'anonymous')` sessions to the primary admin."""
    with _MIGRATION_LOCK:
        primary = _resolve_primary_owner(data_dir)
        if primary is None:
            return {"extraction_claimed": 0, "qa_claimed": 0}
        owner_username, owner_display = primary
        extraction_claimed = 0
        qa_claimed = 0

        # 1. Migrate legacy Builder sessions in SQLite
        sqlite_path = ensure_extraction_session_tables(data_dir)
        with get_db_connection(sqlite_path) as conn:
            cur = conn.execute(
                """
                UPDATE extraction_sessions
                SET created_by = ?
                WHERE TRIM(COALESCE(created_by, '')) = ''
                   OR LOWER(TRIM(created_by)) = 'anonymous'
                """,
                (owner_username,),
            )
            extraction_claimed = max(0, int(cur.rowcount or 0))
            conn.commit()

        # 2. Migrate legacy QA session meta.json files & any local attachments
        s_root = sessions_root(data_dir)
        local_uploads_root = qa_uploads_root(data_dir) / "local"
        for entry in sorted(s_root.iterdir()):
            if not entry.is_dir():
                continue
            meta_path = entry / "meta.json"
            if not meta_path.is_file():
                continue
            with _SESSION_META_LOCK:
                try:
                    raw = json.loads(meta_path.read_text(encoding="utf-8"))
                except Exception:
                    continue
                if not isinstance(raw, dict):
                    continue
                cur_owner = str(raw.get("created_by") or "").strip().lower()
                if cur_owner not in _LEGACY_OWNERS:
                    continue
                raw["created_by"] = owner_username
                if not str(raw.get("created_by_name") or "").strip():
                    raw["created_by_name"] = owner_display
                _atomic_write_text(
                    meta_path, json.dumps(raw, ensure_ascii=False, indent=2) + "\n"
                )
                qa_claimed += 1

            # Migrate any legacy `qa_uploads/local/<sid>` to `qa_uploads/<owner_username>/<sid>`
            sid = entry.name
            legacy_att = local_uploads_root / sid
            if legacy_att.is_dir() and owner_username != "local":
                try:
                    dst_att = get_qa_attachments_dir(data_dir, owner_username, sid, create=False)
                    if not dst_att.exists():
                        dst_att.parent.mkdir(parents=True, exist_ok=True)
                        shutil.move(str(legacy_att), str(dst_att))
                except Exception:
                    pass

        return {
            "extraction_claimed": extraction_claimed,
            "qa_claimed": qa_claimed,
        }
