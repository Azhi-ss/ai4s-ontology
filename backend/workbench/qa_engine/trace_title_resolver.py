"""Human-readable literature title mapping & native-tool trace step formatter (SA-12 / SA-13)."""

from __future__ import annotations

from pathlib import Path
import re
import threading
from typing import Any

from workbench.qa_engine.literature_reader import read_domain_literature_manifest

_TITLE_MAP_LOCK = threading.Lock()
_TITLE_MAP_CACHE: dict[tuple[str, int], dict[str, str]] = {}
_OPAQUE_ID_RE = re.compile(
    r"^(?:[A-Z]{1,6}_[A-Za-z0-9_.-]{3,}|[A-Z]{1,3}\d{1,4}|[a-f0-9]{8,})$"
)
_SEARCH_HIT_SID_RE = re.compile(r"\bsource_id=([A-Za-z0-9_.-]+)")


def _short_title(title: str, max_len: int = 34) -> str:
    clean = " ".join((title or "").split()).strip()
    if len(clean) <= max_len:
        return clean
    return clean[: max_len - 1].rstrip() + "…"


def _load_domain_title_map(data_dir: Path, domain_id: str) -> dict[str, str]:
    mpath = data_dir / "domains" / domain_id / "literature-manifest.json"
    if not mpath.is_file():
        return {}
    try:
        mtime_ns = mpath.stat().st_mtime_ns
    except OSError:
        return {}
    cache_key = (str(mpath.resolve()), mtime_ns)
    with _TITLE_MAP_LOCK:
        cached = _TITLE_MAP_CACHE.get(cache_key)
        if cached is not None:
            return cached

    mapping: dict[str, str] = {}
    try:
        mf = read_domain_literature_manifest(data_dir, domain_id)
    except Exception:
        mf = None
    if mf is not None:
        for ent in mf.entries:
            title = (ent.title or "").strip()
            if not title:
                continue
            keys = [ent.source_id, *ent.alias_source_ids]
            if ent.code_number:
                keys.append(ent.code_number)
            if ent.parsed_rel_path:
                keys.append(Path(ent.parsed_rel_path).stem)
            for k in keys:
                ck = (k or "").strip()
                if ck:
                    mapping[ck] = title
                    mapping[ck.lower()] = title
        for u in mf.unaligned_sources:
            title = (u.title or "").strip()
            if not title:
                continue
            for k in (u.source_id, u.code_number or ""):
                ck = k.strip()
                if ck:
                    mapping.setdefault(ck, title)
                    mapping.setdefault(ck.lower(), title)

    with _TITLE_MAP_LOCK:
        if len(_TITLE_MAP_CACHE) > 64:
            _TITLE_MAP_CACHE.clear()
        _TITLE_MAP_CACHE[cache_key] = mapping
    return mapping


def build_source_title_map(
    data_dir: Path | None,
    domain_ids: list[str] | None = None,
) -> dict[str, str]:
    """Build `source_id -> human title` lookup map across scoped (or all) domains."""
    if data_dir is None:
        return {}
    doms_dir = data_dir / "domains"
    if not doms_dir.is_dir():
        return {}

    target_doms: list[str]
    if domain_ids:
        target_doms = list(dict.fromkeys(d.strip() for d in domain_ids if d and d.strip()))
    else:
        target_doms = sorted(p.name for p in doms_dir.iterdir() if p.is_dir())

    merged: dict[str, str] = {}
    for did in target_doms:
        for k, v in _load_domain_title_map(data_dir, did).items():
            merged.setdefault(k, v)
    return merged


def lookup_source_title(source_id: str, title_map: dict[str, str]) -> str:
    """Resolve `source_id` to human title; never expose opaque internal hashes."""
    sid = (source_id or "").strip()
    if not sid:
        return "领域文献目录"
    found = title_map.get(sid) or title_map.get(sid.lower())
    if found:
        return found
    if _OPAQUE_ID_RE.match(sid):
        return "领域文献目录"
    return sid


def resolve_library_hit_titles(
    source_ids: list[str],
    title_map: dict[str, str],
) -> list[dict[str, str]]:
    """Return deduplicated `[{source_id, title}]` with human-readable titles."""
    out: list[dict[str, str]] = []
    seen_titles: set[str] = set()
    for raw_sid in source_ids or []:
        sid = str(raw_sid or "").strip()
        if not sid or sid.upper() == "S0":
            continue
        title = lookup_source_title(sid, title_map)
        if title in seen_titles and title == "领域文献目录":
            continue
        seen_titles.add(title)
        out.append({"source_id": sid, "title": title})
    return out


def format_native_tool_trace_step(
    *,
    step: int,
    tool_name: str,
    tool_args: dict[str, Any] | None,
    output: str,
    duration_ms: int,
    title_map: dict[str, str],
) -> dict[str, Any] | None:
    """Format native `library_read` / `submit_citations` tool calls into concise readable trace steps."""
    tname = (tool_name or "").strip().lower()
    args = tool_args if isinstance(tool_args, dict) else {}

    if tname == "library_read":
        action = str(args.get("action") or "").strip().lower()
        if action == "catalog":
            return {
                "step": int(max(1, step)),
                "kind": "馆藏目录",
                "command_summary": "查阅领域文献目录",
                "duration_ms": int(max(0, duration_ms)),
                "library_hits": [],
                "library_hit_titles": [],
            }
        if action == "search":
            query = " ".join(str(args.get("query") or "").split()).strip()
            hits: list[str] = []
            seen: set[str] = set()
            for m in _SEARCH_HIT_SID_RE.finditer(output or ""):
                sid = m.group(1).strip()
                if sid and sid.upper() != "S0" and sid not in seen:
                    seen.add(sid)
                    hits.append(sid)
            sid_filter = str(args.get("source_id") or "").strip()
            if sid_filter and sid_filter not in seen:
                hits.insert(0, sid_filter)
            hits = hits[:8]
            q_label = query[:42] + ("…" if len(query) > 42 else "")
            summary = f"检索关键词「{q_label}」" if q_label else "检索本地领域文献"
            return {
                "step": int(max(1, step)),
                "kind": "馆藏检索",
                "command_summary": summary,
                "duration_ms": int(max(0, duration_ms)),
                "library_hits": hits,
                "library_hit_titles": resolve_library_hit_titles(hits, title_map),
            }
        if action == "read":
            sid = str(args.get("source_id") or "").strip()
            page = args.get("page")
            full_title = lookup_source_title(sid, title_map) if sid else "领域文献"
            short_t = _short_title(full_title)
            if page is not None and str(page).strip():
                summary = f"查阅《{short_t}》第 {page} 页"
            else:
                summary = f"查阅《{short_t}》原文段落"
            hits = [sid] if sid else []
            return {
                "step": int(max(1, step)),
                "kind": "原文精读",
                "command_summary": summary,
                "duration_ms": int(max(0, duration_ms)),
                "library_hits": hits,
                "library_hit_titles": resolve_library_hit_titles(hits, title_map),
            }

    if tname == "submit_citations":
        cites = args.get("citations") if isinstance(args.get("citations"), list) else []
        lib_hits: list[str] = []
        seen_c: set[str] = set()
        for c in cites:
            if not isinstance(c, dict):
                continue
            if str(c.get("source_type") or "library").lower() != "library":
                continue
            sid = str(c.get("source_id") or "").strip()
            if sid and sid.upper() != "S0" and sid not in seen_c:
                seen_c.add(sid)
                lib_hits.append(sid)
        n_cites = len(cites)
        summary = f"完成 {n_cites} 处原文引句核验" if n_cites > 0 else "核验本轮引文记录"
        return {
            "step": int(max(1, step)),
            "kind": "数据分析",
            "command_summary": summary,
            "duration_ms": int(max(0, duration_ms)),
            "library_hits": lib_hits[:12],
            "library_hit_titles": resolve_library_hit_titles(lib_hits[:12], title_map),
        }

    return None


def enrich_trace_steps_with_titles(
    trace_steps: list[dict[str, Any]],
    *,
    data_dir: Path | None,
    domain_ids: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Backfill `library_hit_titles` on persisted `trace_steps` so legacy sessions show book titles."""
    if not trace_steps:
        return []
    title_map = build_source_title_map(data_dir, domain_ids)
    out: list[dict[str, Any]] = []
    for raw in trace_steps:
        if not isinstance(raw, dict):
            continue
        item = dict(raw)
        hits = [str(h) for h in (item.get("library_hits") or []) if h]
        if hits and not item.get("library_hit_titles"):
            item["library_hit_titles"] = resolve_library_hit_titles(hits, title_map)
        out.append(item)
    return out


__all__ = [
    "build_source_title_map",
    "enrich_trace_steps_with_titles",
    "format_native_tool_trace_step",
    "lookup_source_title",
    "resolve_library_hit_titles",
]
