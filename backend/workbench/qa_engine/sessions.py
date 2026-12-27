"""Filesystem session workspace manager (.workbench/sessions/<session_id>/)."""

from __future__ import annotations

import json
import re
import shutil
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from workbench.meta_schema.atlas_v1 import normalize_module_id
from workbench.qa_engine.freehand_runtime.calltrace import trace_dir as freehand_trace_dir
from workbench.qa_engine.trace_extractor import build_trace_steps_from_tools
from workbench.qa_engine.trace_title_resolver import enrich_trace_steps_with_titles

_VALID_SESSION_RE = re.compile(r"^[A-Za-z0-9_-]{4,64}$")
_RESERVED_SESSION_FILES = frozenset(
    {"meta.json", "transcript.json", "config.json", "citations.json"}
)
_UI_MESSAGES_FILE = ".ui_messages.json"
_SESSION_META_LOCK = threading.RLock()
_QA_ACTIVE_TURNS_LOCK = threading.Lock()
_QA_ACTIVE_TURNS: dict[tuple[str, str], str] = {}


class ScopeLockedError(ValueError):
    """Raised when attempting to alter graph scopes of a locked session."""


class QaSessionBusyError(RuntimeError):
    """Raised when a QA session already has an active streaming turn in flight."""


class QaSessionDeletedError(RuntimeError):
    """Raised when an operation targets a QA session that has been tombstoned for deletion."""


def _atomic_write_text(path: Path, content: str) -> None:
    """Write text atomically via a same-directory temp file and replace."""
    tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex[:8]}.tmp")
    tmp.write_text(content, encoding="utf-8")
    tmp.replace(path)


def acquire_qa_session_turn_lock(data_dir: Path, session_id: str) -> str:
    """Acquire an in-process per-session QA turn lock; raise QaSessionBusyError on same-session conflict."""
    sid = validate_session_id(session_id)
    key = (str(data_dir.resolve()), sid)
    turn_id = uuid.uuid4().hex[:12]
    with _QA_ACTIVE_TURNS_LOCK:
        if key in _QA_ACTIVE_TURNS:
            raise QaSessionBusyError("当前会话正在回答中，请等待完成或停止后再发送。")
        _QA_ACTIVE_TURNS[key] = turn_id
    return turn_id


def release_qa_session_turn_lock(data_dir: Path, session_id: str, turn_id: str) -> None:
    """Release the per-session QA turn lock if still owned by `turn_id`."""
    sid = validate_session_id(session_id)
    key = (str(data_dir.resolve()), sid)
    with _QA_ACTIVE_TURNS_LOCK:
        if _QA_ACTIVE_TURNS.get(key) == turn_id:
            _QA_ACTIVE_TURNS.pop(key, None)


def get_active_qa_session_ids(data_dir: Path) -> list[str]:
    """Return all currently streaming QA session IDs for `data_dir`."""
    root = str(data_dir.resolve())
    with _QA_ACTIVE_TURNS_LOCK:
        return [sid for (d, sid) in _QA_ACTIVE_TURNS if d == root]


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


def get_session_trace_dir(data_dir: Path, session_id: str) -> Path:
    return freehand_trace_dir(get_session_dir(data_dir, session_id))


def list_session_draft_files(session_dir: Path) -> list[str]:
    if not session_dir.exists():
        return []
    found: list[str] = []
    for item in sorted(session_dir.glob("*.json")):
        if item.name in _RESERVED_SESSION_FILES or item.name.startswith("."):
            continue
        found.append(item.name)
    return found


def normalize_scopes(
    scopes: list[dict[str, Any]] | None = None,
    *,
    domain_id: str | None = None,
    version: str | None = None,
    module_id: str | None = None,
) -> list[dict[str, str]]:
    """Deduplicate and normalize [{domain_id, version, (optional) module_id}] scope entries."""
    fallback_mid = normalize_module_id(module_id) or ""
    raw_items: list[dict[str, Any]] = []
    if scopes is not None:
        raw_items = list(scopes)
    elif domain_id and str(domain_id).strip():
        entry: dict[str, Any] = {
            "domain_id": str(domain_id).strip(),
            "version": str(version or "").strip(),
        }
        if fallback_mid:
            entry["module_id"] = fallback_mid
        raw_items = [entry]

    out: list[dict[str, str]] = []
    seen: set[tuple[str, str, str]] = set()
    for item in raw_items:
        if not isinstance(item, dict):
            continue
        did = str(item.get("domain_id") or "").strip()
        ver = str(item.get("version") or "").strip()
        mid = normalize_module_id(item.get("module_id")) or (
            fallback_mid if len(raw_items) == 1 else ""
        )
        if not did:
            continue
        key = (did, ver, mid)
        if key in seen:
            continue
        seen.add(key)
        norm_entry: dict[str, str] = {"domain_id": did, "version": ver}
        if mid:
            norm_entry["module_id"] = mid
        out.append(norm_entry)

    if not out:
        raise ValueError("At least one ontology graph scope is required")
    return out


def scopes_signature(scopes: list[dict[str, Any]]) -> frozenset[tuple[str, str]]:
    """Return canonical unordered signature of locked material scopes `(domain_id, version)`.

    OW-34: Same-material QA is unified across all M1–M8 partitions, so legacy `module_id` differences
    within the same `(domain_id, version)` never trigger spurious 409 lock conflicts.
    """
    return frozenset(
        (
            str(s.get("domain_id") or "").strip(),
            str(s.get("version") or "").strip(),
        )
        for s in scopes
        if isinstance(s, dict) and str(s.get("domain_id") or "").strip()
    )


def _is_default_title(meta: dict[str, Any]) -> bool:
    if meta.get("is_default_title") is True:
        return True
    title = str(meta.get("title") or "").strip()
    return title in {"", "新对话"} or title.endswith(" 新对话") or title.endswith(" 全域问答")


def _normalize_meta_dict(session_dir: Path, raw: dict[str, Any]) -> dict[str, Any]:
    """Normalize legacy or current meta.json into canonical schema with scopes + scope_locked."""
    meta = dict(raw)
    msg_count = int(meta.get("message_count") or 0)
    if msg_count == 0 and ("scope_locked" not in meta or "message_count" not in meta):
        ui_msgs = read_ui_messages(session_dir)
        if ui_msgs:
            msg_count = len(ui_msgs)

    raw_scopes = meta.get("scopes")
    norm_scopes: list[dict[str, str]] = []
    if isinstance(raw_scopes, list) and raw_scopes:
        try:
            norm_scopes = normalize_scopes(raw_scopes)
        except ValueError:
            norm_scopes = []
    if not norm_scopes:
        legacy_dom = str(meta.get("domain_id") or "").strip()
        legacy_ver = str(meta.get("version") or "").strip()
        if legacy_dom:
            norm_scopes = [{"domain_id": legacy_dom, "version": legacy_ver}]

    raw_locked = meta.get("scope_locked")
    scope_locked = bool(raw_locked) if isinstance(raw_locked, bool) else False
    if msg_count > 0:
        scope_locked = True

    raw_ws = meta.get("web_search_enabled")
    meta["web_search_enabled"] = bool(raw_ws) if isinstance(raw_ws, bool) else True
    meta["pinned"] = bool(meta.get("pinned", False))
    derived_mid = normalize_module_id(meta.get("module_id")) or (
        normalize_module_id(norm_scopes[0].get("module_id")) if norm_scopes else ""
    ) or ""
    meta["module_id"] = derived_mid
    meta["scopes"] = norm_scopes
    meta["scope_locked"] = scope_locked
    meta["message_count"] = msg_count
    if norm_scopes:
        meta["domain_id"] = norm_scopes[0]["domain_id"]
        meta["version"] = norm_scopes[0]["version"]
    else:
        meta["domain_id"] = str(meta.get("domain_id") or "")
        meta["version"] = str(meta.get("version") or "")
    return meta


def create_session(
    data_dir: Path,
    *,
    domain_id: str | None = None,
    version: str | None = None,
    scopes: list[dict[str, Any]] | None = None,
    title: str | None = None,
    session_id: str | None = None,
    is_default_title: bool | None = None,
    web_search_enabled: bool = True,
    module_id: str | None = None,
    created_by: str = "",
    created_by_name: str = "",
) -> dict[str, Any]:
    sid = validate_session_id(session_id or f"chat_{uuid.uuid4().hex[:12]}")
    from workbench.qa_engine.qa_cancel_registry import is_qa_session_deleted

    if is_qa_session_deleted(data_dir, sid):
        raise QaSessionDeletedError(f"QA 会话 '{sid}' 已被删除，禁止重新创建。")

    sdir = get_session_dir(data_dir, sid)
    now = _utc_iso()
    meta_path = sdir / "meta.json"
    ui_messages_path = sdir / _UI_MESSAGES_FILE
    notes_path = sdir / "notes.md"

    norm_scopes = normalize_scopes(
        scopes, domain_id=domain_id, version=version, module_id=module_id
    )
    clean_title = (title or "").strip() or "新对话"
    default_flag = (
        bool(is_default_title)
        if is_default_title is not None
        else (clean_title == "新对话" or clean_title.endswith(" 新对话"))
    )

    meta = {
        "session_id": sid,
        "title": clean_title,
        "is_default_title": default_flag,
        "pinned": False,
        "domain_id": norm_scopes[0]["domain_id"],
        "version": norm_scopes[0]["version"],
        "scopes": norm_scopes,
        "scope_locked": False,
        "module_id": norm_scopes[0].get("module_id") or normalize_module_id(module_id) or "",
        "web_search_enabled": bool(web_search_enabled),
        "created_by": (created_by or "").strip(),
        "created_by_name": (created_by_name or created_by or "").strip(),
        "created_at": now,
        "updated_at": now,
        "last_context_pct": 0.0,
        "message_count": 0,
    }
    with _SESSION_META_LOCK:
        if is_qa_session_deleted(data_dir, sid):
            raise QaSessionDeletedError(f"QA 会话 '{sid}' 已被删除，禁止重新创建。")
        if meta_path.exists():
            return get_session(data_dir, sid)
        sdir.mkdir(parents=True, exist_ok=True)
        _atomic_write_text(
            meta_path, json.dumps(meta, ensure_ascii=False, indent=2) + "\n"
        )
        if not ui_messages_path.exists():
            _atomic_write_text(ui_messages_path, "[]\n")
        if not notes_path.exists():
            _atomic_write_text(notes_path, "# Session Notes\n\n")
    return {**meta, "messages": [], "draft_files": []}


def _enrich_legacy_trace_steps(
    messages: list[dict[str, Any]],
    *,
    data_dir: Path | None = None,
    session_dir: Path | None = None,
    domain_ids: list[str] | None = None,
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for msg in messages:
        if not isinstance(msg, dict):
            continue
        if msg.get("role") == "assistant":
            existing_traces = msg.get("trace_steps")
            if (
                not existing_traces
                and isinstance(msg.get("tools"), list)
                and msg.get("tools")
            ):
                enriched = dict(msg)
                enriched["trace_steps"] = build_trace_steps_from_tools(
                    msg["tools"], data_dir=data_dir, session_dir=session_dir
                )
                out.append(enriched)
            elif isinstance(existing_traces, list) and existing_traces and data_dir is not None:
                enriched = dict(msg)
                enriched["trace_steps"] = enrich_trace_steps_with_titles(
                    existing_traces, data_dir=data_dir, domain_ids=domain_ids
                )
                out.append(enriched)
            else:
                out.append(msg)
        else:
            out.append(msg)
    return out


def read_ui_messages(
    session_dir: Path,
    data_dir: Path | None = None,
    domain_ids: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Read UI chat display messages (.ui_messages.json), with fallback for legacy list transcripts."""
    ui_path = session_dir / _UI_MESSAGES_FILE
    if ui_path.is_file():
        try:
            raw = json.loads(ui_path.read_text(encoding="utf-8"))
            if isinstance(raw, list):
                return _enrich_legacy_trace_steps(
                    raw, data_dir=data_dir, session_dir=session_dir, domain_ids=domain_ids
                )
        except Exception:
            pass
    tpath = session_dir / "transcript.json"
    if tpath.is_file():
        try:
            raw = json.loads(tpath.read_text(encoding="utf-8"))
            if isinstance(raw, list):
                return _enrich_legacy_trace_steps(
                    raw, data_dir=data_dir, session_dir=session_dir, domain_ids=domain_ids
                )
        except Exception:
            pass
    return []


def read_session_meta(session_dir: Path) -> dict[str, Any]:
    mpath = session_dir / "meta.json"
    if not mpath.is_file():
        return {}
    try:
        raw = json.loads(mpath.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return {}
        return _normalize_meta_dict(session_dir, raw)
    except Exception:
        return {}


def list_sessions(
    data_dir: Path,
    domain_id: str | None = None,
    module_id: str | None = None,
    *,
    owner_keys: set[str] | None = None,
) -> list[dict[str, Any]]:
    root = sessions_root(data_dir)
    rows: list[dict[str, Any]] = []
    lock_module = normalize_module_id(module_id)
    for entry in sorted(root.iterdir()):
        if not entry.is_dir():
            continue
        meta = read_session_meta(entry)
        if not meta:
            continue
        if lock_module and normalize_module_id(meta.get("module_id")) != lock_module:
            continue
        if owner_keys is not None:
            owner = str(meta.get("created_by") or "").strip()
            if not owner or owner not in owner_keys:
                continue
        if domain_id:
            scope_doms = {s["domain_id"] for s in meta.get("scopes") or []}
            if domain_id not in scope_doms and meta.get("domain_id") != domain_id:
                continue
        meta["draft_files"] = list_session_draft_files(entry)
        rows.append(meta)
    rows.sort(
        key=lambda r: (1 if r.get("pinned") else 0, str(r.get("updated_at") or "")),
        reverse=True,
    )
    return rows


def get_session(data_dir: Path, session_id: str) -> dict[str, Any]:
    sdir = get_session_dir(data_dir, session_id)
    if not (sdir / "meta.json").is_file():
        raise FileNotFoundError(f"Session not found: {session_id}")
    meta = read_session_meta(sdir)
    dom_ids = [
        str(sc.get("domain_id") or "").strip()
        for sc in (meta.get("scopes") or [])
        if isinstance(sc, dict) and str(sc.get("domain_id") or "").strip()
    ]
    messages = read_ui_messages(sdir, data_dir=data_dir, domain_ids=dom_ids or None)
    if len(messages) > int(meta.get("message_count") or 0):
        meta["message_count"] = len(messages)
        meta["scope_locked"] = True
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


def update_session_web_search(
    data_dir: Path,
    session_id: str,
    *,
    web_search_enabled: bool,
) -> dict[str, Any]:
    """Update `web_search_enabled` toggle on an existing session (allowed even after scope lock)."""
    return update_session_metadata(
        data_dir, session_id, web_search_enabled=web_search_enabled
    )


def update_session_metadata(
    data_dir: Path,
    session_id: str,
    *,
    title: str | None = None,
    pinned: bool | None = None,
    web_search_enabled: bool | None = None,
) -> dict[str, Any]:
    """Update mutable session metadata (`title`, `pinned`, `web_search_enabled`), allowed even when scope_locked."""
    sdir = get_session_dir(data_dir, session_id)
    meta_path = sdir / "meta.json"
    with _SESSION_META_LOCK:
        if not meta_path.is_file():
            raise FileNotFoundError(f"Session not found: {session_id}")
        meta = read_session_meta(sdir)
        changed = False
        if title is not None:
            clean_title = title.strip()
            if not clean_title:
                raise ValueError("会话标题不能为空。")
            meta["title"] = clean_title
            meta["is_default_title"] = False
            changed = True
        if pinned is not None:
            meta["pinned"] = bool(pinned)
            changed = True
        if web_search_enabled is not None:
            meta["web_search_enabled"] = bool(web_search_enabled)
            changed = True
        if changed:
            meta["updated_at"] = _utc_iso()
            _atomic_write_text(
                meta_path, json.dumps(meta, ensure_ascii=False, indent=2) + "\n"
            )
    return get_session(data_dir, session_id)


def update_session_scopes(
    data_dir: Path,
    session_id: str,
    *,
    scopes: list[dict[str, Any]],
    default_title: str | None = None,
    title: str | None = None,
    web_search_enabled: bool | None = None,
    module_id: str | None = None,
) -> dict[str, Any]:
    """Update scopes on an unlocked session; raises ScopeLockedError once locked."""
    sdir = get_session_dir(data_dir, session_id)
    meta_path = sdir / "meta.json"
    with _SESSION_META_LOCK:
        if not meta_path.is_file():
            raise FileNotFoundError(f"Session not found: {session_id}")
        meta = read_session_meta(sdir)
        if meta.get("scope_locked") or int(meta.get("message_count") or 0) > 0:
            raise ScopeLockedError("该会话已锁定图谱范围，发送首问后不可修改；请新建对话切换图谱。")

        norm_scopes = normalize_scopes(scopes, module_id=module_id)
        meta["scopes"] = norm_scopes
        meta["domain_id"] = norm_scopes[0]["domain_id"]
        meta["version"] = norm_scopes[0]["version"]
        if web_search_enabled is not None:
            meta["web_search_enabled"] = bool(web_search_enabled)
        if module_id is not None:
            meta["module_id"] = normalize_module_id(module_id) or ""
        else:
            meta["module_id"] = norm_scopes[0].get("module_id") or ""
        if title is not None and title.strip():
            meta["title"] = title.strip()
            meta["is_default_title"] = False
        elif default_title and _is_default_title(meta):
            meta["title"] = default_title.strip()
            meta["is_default_title"] = True
        meta["updated_at"] = _utc_iso()
        _atomic_write_text(
            meta_path, json.dumps(meta, ensure_ascii=False, indent=2) + "\n"
        )
    return get_session(data_dir, session_id)


def lock_session_scope(
    data_dir: Path,
    session_id: str,
    *,
    scopes: list[dict[str, Any]] | None = None,
    default_title: str | None = None,
) -> dict[str, Any]:
    """Lock session scope when the first user prompt starts; reject mismatched scopes if already locked."""
    from workbench.qa_engine.qa_cancel_registry import is_qa_session_deleted

    sdir = get_session_dir(data_dir, session_id)
    meta_path = sdir / "meta.json"
    with _SESSION_META_LOCK:
        if is_qa_session_deleted(data_dir, session_id):
            raise QaSessionDeletedError(f"QA 会话 '{session_id}' 已被删除。")
        if not meta_path.is_file():
            raise FileNotFoundError(f"Session not found: {session_id}")
        meta = read_session_meta(sdir)
        existing_scopes = list(meta.get("scopes") or [])

        if meta.get("scope_locked") or int(meta.get("message_count") or 0) > 0:
            if scopes is not None:
                requested = normalize_scopes(scopes)
                if scopes_signature(requested) != scopes_signature(existing_scopes):
                    raise ScopeLockedError(
                        "该会话已锁定图谱范围，请求范围与已锁定范围不一致；请新建对话切换图谱。"
                    )
            if not meta.get("scope_locked"):
                meta["scope_locked"] = True
                _atomic_write_text(
                    meta_path, json.dumps(meta, ensure_ascii=False, indent=2) + "\n"
                )
            return meta

        final_scopes = normalize_scopes(scopes) if scopes is not None else normalize_scopes(existing_scopes)
        meta["scopes"] = final_scopes
        meta["domain_id"] = final_scopes[0]["domain_id"]
        meta["version"] = final_scopes[0]["version"]
        meta["module_id"] = final_scopes[0].get("module_id") or meta.get("module_id") or ""
        meta["scope_locked"] = True
        if default_title and _is_default_title(meta):
            meta["title"] = default_title.strip()
            meta["is_default_title"] = True
        meta["updated_at"] = _utc_iso()
        _atomic_write_text(
            meta_path, json.dumps(meta, ensure_ascii=False, indent=2) + "\n"
        )
        return meta


def save_session_turn(
    data_dir: Path,
    session_id: str,
    *,
    domain_id: str | None = None,
    version: str | None = None,
    scopes: list[dict[str, Any]] | None = None,
    user_text: str,
    assistant_record: dict[str, Any],
    context_used_pct: float,
    web_search_enabled: bool | None = None,
) -> dict[str, Any]:
    from workbench.qa_engine.qa_cancel_registry import is_qa_session_deleted

    sdir = get_session_dir(data_dir, session_id)
    with _SESSION_META_LOCK:
        if is_qa_session_deleted(data_dir, session_id):
            return {}
        if not (sdir / "meta.json").is_file():
            create_session(
                data_dir,
                domain_id=domain_id,
                version=version,
                scopes=scopes,
                title=user_text[:28],
                session_id=session_id,
                is_default_title=False,
            )
        meta = read_session_meta(sdir)
        ui_messages = read_ui_messages(sdir)
        now = _utc_iso()

        if not ui_messages or _is_default_title(meta):
            first_line = user_text.strip().splitlines()[0][:28] if user_text.strip() else ""
            if first_line:
                meta["title"] = first_line
                meta["is_default_title"] = False

        ui_messages.append(
            {
                "id": f"u_{int(datetime.now(timezone.utc).timestamp() * 1000)}",
                "role": "user",
                "content": user_text,
                "created_at": now,
            }
        )
        ui_messages.append({**assistant_record, "role": "assistant", "created_at": now})

        _atomic_write_text(
            sdir / _UI_MESSAGES_FILE,
            json.dumps(ui_messages, ensure_ascii=False, indent=2) + "\n",
        )
        final_scopes = (
            normalize_scopes(scopes)
            if scopes is not None
            else (
                meta.get("scopes")
                or normalize_scopes(domain_id=domain_id, version=version)
            )
        )
        meta["scopes"] = final_scopes
        meta["scope_locked"] = True
        if web_search_enabled is not None:
            meta["web_search_enabled"] = bool(web_search_enabled)
        meta["domain_id"] = final_scopes[0]["domain_id"]
        meta["version"] = final_scopes[0]["version"]
        meta["updated_at"] = now
        meta["last_context_pct"] = round(context_used_pct, 1)
        meta["message_count"] = len(ui_messages)
        _atomic_write_text(
            sdir / "meta.json",
            json.dumps(meta, ensure_ascii=False, indent=2) + "\n",
        )
        return {**meta, "draft_files": list_session_draft_files(sdir)}


def delete_session(data_dir: Path, session_id: str) -> None:
    root = sessions_root(data_dir).resolve()
    sdir = get_session_dir(data_dir, session_id).resolve()
    sdir.relative_to(root)
    if sdir == root:
        raise ValueError("Refusing to delete QA sessions root directory")
    tdir = freehand_trace_dir(sdir)
    with _SESSION_META_LOCK:
        if sdir.exists():
            shutil.rmtree(sdir)
        if tdir.exists():
            shutil.rmtree(tdir)
