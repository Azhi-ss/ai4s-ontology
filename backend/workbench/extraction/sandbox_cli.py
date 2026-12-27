#!/usr/bin/env python3
"""Stdlib-only sandbox CLI (`extraction_cli.py`) talking ONLY to the host loopback academic/validation bridge."""

from __future__ import annotations

import argparse
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import socket
import sys
from typing import Any
import urllib.error
import urllib.request

GROUPS = ("entity_types", "relation_types", "properties", "parameter_catalog")


class _UnixHTTPConnection(http.client.HTTPConnection):
    def __init__(self, socket_path: str, timeout: float = 120.0) -> None:
        super().__init__("localhost", timeout=timeout)
        self._socket_path = socket_path

    def connect(self) -> None:
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.settimeout(self.timeout)
        sock.connect(self._socket_path)
        self.sock = sock


def _default_baseline_path() -> Path:
    nested = Path("baseline") / "ontology.json"
    return nested if nested.is_file() else Path("baseline_ontology.json")


def _bridge_post(route: str, payload: dict[str, Any], timeout_s: float = 120.0) -> dict[str, Any]:
    base_url = (os.environ.get("EXTRACTION_BRIDGE_URL") or "").rstrip("/")
    token = os.environ.get("EXTRACTION_BRIDGE_TOKEN") or ""
    if not base_url or not token:
        raise SystemExit(
            "ERROR: EXTRACTION_BRIDGE_URL / EXTRACTION_BRIDGE_TOKEN not configured in sandbox."
        )
    body_bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = {
        "Content-Type": "application/json; charset=utf-8",
        "Authorization": f"Bearer {token}",
    }
    if base_url.startswith("unix://"):
        sock_path = base_url[len("unix://") :]
        conn = _UnixHTTPConnection(sock_path, timeout=timeout_s)
        try:
            conn.request("POST", route, body=body_bytes, headers=headers)
            resp = conn.getresponse()
            raw_text = resp.read().decode("utf-8", errors="replace")
            try:
                parsed = json.loads(raw_text)
                if isinstance(parsed, dict):
                    return parsed
                return {"ok": False, "http_status": resp.status, "error": raw_text[:800]}
            except json.JSONDecodeError:
                return {"ok": False, "http_status": resp.status, "error": raw_text[:800]}
        finally:
            conn.close()
    req = urllib.request.Request(
        f"{base_url}{route}",
        data=body_bytes,
        method="POST",
        headers=headers,
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        try:
            return json.loads(body)
        except json.JSONDecodeError:
            return {"ok": False, "http_status": exc.code, "error": body[:800]}


def _load_baseline(path: Path) -> dict[str, Any]:
    resolved = path if path.is_file() else _default_baseline_path()
    if not resolved.is_file():
        raise SystemExit(f"ERROR: baseline ontology not found at {path}")
    return json.loads(resolved.read_text(encoding="utf-8"))


def _read_candidates_file(cpath: Path) -> list[dict[str, Any]]:
    if not cpath.is_file():
        return []
    try:
        raw = json.loads(cpath.read_text(encoding="utf-8"))
        if isinstance(raw, list):
            return [dict(x) for x in raw if isinstance(x, dict)]
        if isinstance(raw, dict) and isinstance(raw.get("candidates"), list):
            return [dict(x) for x in raw["candidates"] if isinstance(x, dict)]
    except Exception:  # noqa: BLE001
        return []
    return []


def _cand_dedup_key(item: dict[str, Any]) -> str:
    return (
        str(
            item.get("doi")
            or item.get("pmcid")
            or item.get("arxiv_id")
            or item.get("source_id")
            or item.get("title")
            or ""
        )
        .strip()
        .lower()
    )


def _format_relevance_reason(raw_item: dict[str, Any], query_label: str) -> str:
    sources_str = "+".join(raw_item.get("sources_hit") or []) or "academic_search"
    if raw_item.get("has_jats_xml") and raw_item.get("pmcid"):
        return f"由 {sources_str} 召回（检索词：{query_label[:32]}），具备 Europe PMC JATS XML 结构化全文，适合逐字引句建模。"
    if raw_item.get("fetchable_via_whitelist"):
        return f"由 {sources_str} 召回（检索词：{query_label[:32]}），具备白名单开放获取全文，可直接拉取核验。"
    if raw_item.get("already_in_manifest") and raw_item.get("manifest_inclusion_status") == "included":
        return f"当前领域文献库已收录全文（{raw_item.get('manifest_source_id')}），可直接用于逐字引句核验。"
    return f"由 {sources_str} 召回相关元数据；无白名单开放全文直链，默认不勾选自动拉取（可上传本地 PDF/XML）。"


def _raw_hit_to_candidate(
    raw_item: dict[str, Any],
    query_label: str,
    manifest_by_sid: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    dedup_key = _cand_dedup_key(raw_item) or "untitled"
    cid_hash = hashlib.sha256(dedup_key.encode("utf-8")).hexdigest()[:8]
    in_domain = bool(
        raw_item.get("already_in_manifest")
        and raw_item.get("manifest_inclusion_status") == "included"
    )
    is_oa_ft = bool(raw_item.get("fetchable_via_whitelist") or in_domain)
    pmcid = raw_item.get("pmcid")
    oa_url = raw_item.get("oa_pdf_url") or (
        f"https://www.ebi.ac.uk/europepmc/webservices/rest/{pmcid}/fullTextXML"
        if raw_item.get("has_jats_xml") and pmcid
        else None
    )
    sources_hit = list(raw_item.get("sources_hit") or [])
    manifest_sid = str(raw_item.get("manifest_source_id") or "").strip()
    title = str(raw_item.get("title") or "Untitled Article").strip()
    authors = list(raw_item.get("authors") or [])[:6]
    venue = str(raw_item.get("journal") or raw_item.get("venue") or "").strip()
    if in_domain and manifest_sid:
        sid_map = manifest_by_sid if manifest_by_sid is not None else _load_manifest_by_sid()
        manifest_ent = sid_map.get(manifest_sid)
        if manifest_ent:
            if manifest_ent.get("title"):
                title = str(manifest_ent["title"]).strip()
            if not venue:
                venue = "领域馆藏已收录文献"
    return {
        "candidate_id": f"cand_{cid_hash}",
        "title": title,
        "authors": authors,
        "year": raw_item.get("year"),
        "venue": venue,
        "doi": raw_item.get("doi"),
        "pmcid": pmcid,
        "arxiv_id": raw_item.get("arxiv_id"),
        "oa_url": oa_url,
        "is_oa_fulltext": is_oa_ft,
        "source": "+".join(sources_hit) if sources_hit else ("domain" if in_domain else "search"),
        "abstract": str(raw_item.get("abstract") or "")[:1200],
        "selected": False,
        "relevance_reason": _format_relevance_reason(raw_item, query_label),
        "source_kind": "domain" if in_domain else "search",
        "source_id": raw_item.get("manifest_source_id"),
        "has_jats_xml": bool(raw_item.get("has_jats_xml")),
        "is_oa": bool(raw_item.get("is_oa") or is_oa_ft),
        "sources_hit": sources_hit,
    }


def cmd_ont_summary(args: argparse.Namespace) -> int:
    ont = _load_baseline(args.baseline)
    counts = {g: len(ont.get(g) or []) for g in GROUPS}
    entities = ont.get("entity_types") or []
    child_counts: dict[str, int] = {}
    for e in entities:
        p = e.get("parent")
        if p:
            child_counts[p] = child_counts.get(p, 0) + 1
    roots = [
        {"code": e["code"], "name": e["name"], "direct_children": child_counts.get(e["code"], 0)}
        for e in entities
        if not e.get("parent")
    ]
    major_hubs = sorted(
        [
            {
                "code": e["code"],
                "name": e["name"],
                "parent": e.get("parent"),
                "module": e.get("module"),
                "direct_children": child_counts.get(e["code"], 0),
            }
            for e in entities
            if child_counts.get(e["code"], 0) >= 2
        ],
        key=lambda x: x["direct_children"],
        reverse=True,
    )[:25]
    out = {
        "domain": ont.get("domain"),
        "version": ont.get("version"),
        "total_terms": sum(counts.values()),
        "counts": counts,
        "roots": roots,
        "major_parent_classes": major_hubs,
        "extraction_rules": ont.get("extraction_rules") or "",
    }
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


def cmd_ont_search(args: argparse.Namespace) -> int:
    ont = _load_baseline(args.baseline)
    raw_q = (args.query or "").strip()
    tokens = [t.strip().lower() for t in re.split(r"[|,\s]+", raw_q) if t.strip()]
    kind_map = {
        "entity": ("entity_types",),
        "relation": ("relation_types",),
        "property": ("properties",),
        "parameter": ("parameter_catalog",),
        "all": GROUPS,
    }
    target_groups = kind_map.get(args.kind, GROUPS)
    hits: list[dict[str, Any]] = []
    for g in target_groups:
        for row in ont.get(g) or []:
            hay = " ".join(
                str(row.get(k) or "") for k in ("code", "name", "definition", "module")
            ).lower()
            matched = [tok for tok in tokens if tok in hay]
            if matched:
                slim: dict[str, Any] = {
                    "group": g,
                    "code": row.get("code"),
                    "name": row.get("name"),
                    "definition": (row.get("definition") or "")[:180],
                    "matched_tokens": matched,
                }
                for extra_k in (
                    "parent",
                    "source",
                    "target",
                    "owners",
                    "datatype",
                    "units",
                    "module",
                ):
                    if row.get(extra_k) is not None:
                        slim[extra_k] = row.get(extra_k)
                hits.append(slim)
    hits.sort(key=lambda r: len(r["matched_tokens"]), reverse=True)
    print(
        json.dumps(
            {"query": raw_q, "total_hits": len(hits), "hits": hits[: args.limit]},
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


def cmd_ont_show(args: argparse.Namespace) -> int:
    ont = _load_baseline(args.baseline)
    wanted = set(args.code or [])
    found: list[dict[str, Any]] = []
    for g in GROUPS:
        for row in ont.get(g) or []:
            if row.get("code") in wanted:
                found.append({"group": g, **row})
    print(json.dumps({"requested": list(wanted), "found": found}, ensure_ascii=False, indent=2))
    return 0


def cmd_lit_list(_args: argparse.Namespace) -> int:
    mpath = Path("literature-manifest.json")
    if not mpath.is_file():
        print(json.dumps({"count": 0, "entries": []}, ensure_ascii=False))
        return 0
    data = json.loads(mpath.read_text(encoding="utf-8"))
    entries = []
    for e in data.get("entries") or []:
        sid = e.get("source_id")
        prefer_papers = f"papers/{sid}.md" if sid and (Path("papers") / f"{sid}.md").is_file() else e.get("parsed_rel_path")
        entries.append(
            {
                "source_id": sid,
                "code_number": e.get("code_number"),
                "doi": e.get("doi"),
                "title": e.get("title"),
                "inclusion_status": e.get("inclusion_status"),
                "parsed_rel_path": prefer_papers,
            }
        )
    print(json.dumps({"count": len(entries), "entries": entries}, ensure_ascii=False, indent=2))
    return 0


def cmd_search(args: argparse.Namespace) -> int:
    raw_queries = args.query if isinstance(args.query, list) else [args.query]
    queries = [str(q).strip() for q in raw_queries if str(q).strip()]
    if not queries:
        raise SystemExit("ERROR: search requires at least one non-empty --query")

    cpath = Path(args.output)
    existing = _read_candidates_file(cpath)
    kept: list[dict[str, Any]] = []
    seen_keys: set[str] = set()
    for item in existing:
        is_uploaded = item.get("source_kind") == "uploaded" or item.get("source") == "uploaded"
        if is_uploaded or args.append:
            k = _cand_dedup_key(item)
            if k and k not in seen_keys:
                seen_keys.add(k)
                kept.append(item)

    fresh: list[dict[str, Any]] = []
    query_summaries: list[dict[str, Any]] = []
    manifest_by_sid = _load_manifest_by_sid()
    for q in queries:
        res = _bridge_post("/lit/search", {"query": q, "limit": args.limit}, timeout_s=45.0)
        if not res.get("ok"):
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 1
        query_summaries.append(
            {
                "query": q,
                "deduplicated_count": res.get("deduplicated_count", 0),
                "elapsed_ms": res.get("elapsed_ms", 0),
            }
        )
        for raw_item in res.get("results") or []:
            if not isinstance(raw_item, dict):
                continue
            if raw_item.get("manifest_inclusion_status") == "excluded_pending_review":
                continue
            k = _cand_dedup_key(raw_item)
            if not k or k in seen_keys:
                continue
            seen_keys.add(k)
            fresh.append(_raw_hit_to_candidate(raw_item, q, manifest_by_sid=manifest_by_sid))

    fresh.sort(
        key=lambda c: (
            1 if c.get("has_jats_xml") else 0,
            1 if c.get("is_oa_fulltext") else 0,
            int(c.get("year") or 0),
        ),
        reverse=True,
    )
    merged = kept + fresh[: max(args.limit, 10)]
    already_selected = sum(1 for c in merged if c.get("selected"))
    auto_target = 3
    for c in merged:
        if already_selected >= auto_target:
            break
        if not c.get("selected") and c.get("is_oa_fulltext"):
            c["selected"] = True
            already_selected += 1

    if not args.no_write_candidates:
        cpath.write_text(
            json.dumps(merged, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

    out = {
        "ok": True,
        "queries": query_summaries,
        "candidates_file": None if args.no_write_candidates else str(cpath),
        "candidates_count": len(merged),
        "oa_fulltext_count": sum(1 for c in merged if c.get("is_oa_fulltext")),
        "selected_count": sum(1 for c in merged if c.get("selected")),
        "candidates": [
            {
                "candidate_id": c["candidate_id"],
                "title": c["title"],
                "year": c.get("year"),
                "venue": c.get("venue"),
                "doi": c.get("doi"),
                "pmcid": c.get("pmcid"),
                "arxiv_id": c.get("arxiv_id"),
                "is_oa_fulltext": c.get("is_oa_fulltext"),
                "selected": c.get("selected"),
            }
            for c in merged
        ],
    }
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


def cmd_lit_search(args: argparse.Namespace) -> int:
    res = _bridge_post("/lit/search", {"query": args.query, "limit": args.limit}, timeout_s=45.0)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res.get("ok") else 1


def _load_manifest_by_sid() -> dict[str, dict[str, Any]]:
    mpath = Path("literature-manifest.json")
    if not mpath.is_file():
        return {}
    try:
        data = json.loads(mpath.read_text(encoding="utf-8"))
        return {
            str(e["source_id"]): e
            for e in (data.get("entries") or [])
            if isinstance(e, dict) and e.get("source_id")
        }
    except Exception:  # noqa: BLE001
        return {}


def cmd_fetch(args: argparse.Namespace) -> int:
    direct_url = getattr(args, "oa_url", None) or getattr(args, "pdf_url", None)
    has_direct = any((args.pmcid, args.doi, args.arxiv, direct_url))
    cpath = Path("candidates.json")

    if has_direct and not args.selected and not args.candidate_id:
        res = _bridge_post(
            "/lit/fetch",
            {
                "pmcid": args.pmcid,
                "doi": args.doi,
                "arxiv": args.arxiv,
                "pdf_url": direct_url,
            },
            timeout_s=75.0,
        )
        if res.get("ok") and cpath.is_file():
            cands = _read_candidates_file(cpath)
            changed = False
            for c in cands:
                if (
                    (args.doi and c.get("doi") == args.doi)
                    or (args.pmcid and c.get("pmcid") == args.pmcid)
                    or (args.arxiv and c.get("arxiv_id") == args.arxiv)
                ):
                    c["source_id"] = res.get("source_id")
                    changed = True
            if changed:
                cpath.write_text(json.dumps(cands, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res.get("ok") else 1

    cands = _read_candidates_file(cpath)
    wanted_ids = set(args.candidate_id or [])
    targets = [
        c
        for c in cands
        if (c.get("candidate_id") in wanted_ids if wanted_ids else bool(c.get("selected")))
    ]
    manifest_by_sid = _load_manifest_by_sid()
    fetched_papers: list[dict[str, Any]] = []
    failed: list[dict[str, Any]] = []
    cands_updated = False

    for c in targets:
        existing_sid = str(c.get("source_id") or "").strip()
        if existing_sid and existing_sid in manifest_by_sid:
            ent = manifest_by_sid[existing_sid]
            rel_p = (
                f"papers/{existing_sid}.md"
                if (Path("papers") / f"{existing_sid}.md").is_file()
                else ent.get("parsed_rel_path")
            )
            fetched_papers.append(
                {
                    "candidate_id": c.get("candidate_id"),
                    "source_id": existing_sid,
                    "title": ent.get("title") or c.get("title"),
                    "parsed_path": rel_p,
                    "already_mounted": True,
                }
            )
            continue

        oa_pdf = c.get("oa_pdf_url") or (
            c.get("oa_url")
            if isinstance(c.get("oa_url"), str) and not str(c.get("oa_url")).endswith("/fullTextXML")
            else None
        )
        res = _bridge_post(
            "/lit/fetch",
            {
                "pmcid": c.get("pmcid"),
                "doi": c.get("doi"),
                "arxiv": c.get("arxiv_id"),
                "pdf_url": oa_pdf,
            },
            timeout_s=75.0,
        )
        if res.get("ok"):
            c["source_id"] = res.get("source_id")
            cands_updated = True
            fetched_papers.append(
                {
                    "candidate_id": c.get("candidate_id"),
                    "source_id": res.get("source_id"),
                    "title": res.get("title") or c.get("title"),
                    "parsed_path": res.get("parsed_path"),
                    "block_count": res.get("block_count"),
                    "already_mounted": False,
                }
            )
        else:
            failed.append(
                {
                    "candidate_id": c.get("candidate_id"),
                    "title": c.get("title"),
                    "error": res.get("error"),
                }
            )

    if cands_updated and cpath.is_file():
        cpath.write_text(json.dumps(cands, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    # Also include any uploaded/mounted papers already in literature-manifest.json
    manifest_after = _load_manifest_by_sid() if cands_updated else manifest_by_sid
    known_sids = {p["source_id"] for p in fetched_papers if p.get("source_id")}
    for sid, ent in manifest_after.items():
        if sid not in known_sids and ent.get("inclusion_status") == "included":
            rel_p = (
                f"papers/{sid}.md"
                if (Path("papers") / f"{sid}.md").is_file()
                else ent.get("parsed_rel_path")
            )
            fetched_papers.append(
                {
                    "candidate_id": None,
                    "source_id": sid,
                    "title": ent.get("title"),
                    "parsed_path": rel_p,
                    "already_mounted": True,
                }
            )

    ok_overall = len(fetched_papers) > 0 or (len(targets) == 0 and len(failed) == 0)
    print(
        json.dumps(
            {
                "ok": ok_overall,
                "ready_papers_count": len(fetched_papers),
                "failed_count": len(failed),
                "papers": fetched_papers,
                "failed": failed,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0 if ok_overall else 1


def _parse_target_modules_args(args: argparse.Namespace) -> list[str]:
    mods: list[str] = []
    raw_multi = (getattr(args, "target_modules", None) or "").strip()
    if raw_multi:
        for tok in re.split(r"[,\s;]+", raw_multi):
            c = tok.strip().upper()
            if c and c not in mods:
                mods.append(c)
    t_mod = (getattr(args, "target_module", None) or "").strip().upper()
    if t_mod and t_mod not in mods:
        mods.append(t_mod)
    return mods


def cmd_validate(args: argparse.Namespace) -> int:
    payload: dict[str, Any] = {"draft": str(args.draft)}
    mod_ids = _parse_target_modules_args(args)
    if mod_ids:
        payload["target_module_id"] = mod_ids[0]
        payload["target_module_ids"] = mod_ids
    res = _bridge_post("/validate", payload, timeout_s=90.0)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res.get("passed") or res.get("overall_approved") else 2


def cmd_review_draft(args: argparse.Namespace) -> int:
    res = _bridge_post("/review-draft", {"draft": str(args.draft)}, timeout_s=240.0)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res.get("overall_approved") else 2


def _is_draft_readonly() -> bool:
    return (os.environ.get("EXTRACTION_DRAFT_READONLY") or "").strip().lower() in {"1", "true", "yes"}


def _load_json_arg(raw_json: str | None, file_path: Path | None, use_stdin: bool) -> Any:
    if use_stdin:
        return json.loads(sys.stdin.read())
    if file_path is not None:
        from workbench.extraction.draft_ops import resolve_safe_draft_path
        safe_p = resolve_safe_draft_path(Path.cwd(), str(file_path))
        return json.loads(safe_p.read_text(encoding="utf-8-sig"))
    if raw_json is not None:
        return json.loads(raw_json)
    raise ValueError("Provide --json, --file, or --stdin")


def cmd_draft_show(args: argparse.Namespace) -> int:
    from workbench.extraction.draft_ops import draft_show
    try:
        res = draft_show(Path.cwd(), draft_rel=str(args.draft), codes=args.code, summary_only=bool(args.summary))
    except ValueError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2))
        return 1
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res.get("ok") else 1


def cmd_draft_upsert(args: argparse.Namespace) -> int:
    from workbench.extraction.draft_ops import draft_upsert
    try:
        payload = _load_json_arg(args.json, args.file, bool(args.stdin))
        if args.group and isinstance(payload, dict) and "item" not in payload and "additions" not in payload:
            payload = {"group": args.group, "item": payload}
        res = draft_upsert(Path.cwd(), payload, draft_rel=str(args.draft), readonly_guarded=_is_draft_readonly())
    except Exception as exc:  # noqa: BLE001
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2))
        return 1
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res.get("ok") or res.get("readonly_guarded") else 1


def cmd_draft_patch(args: argparse.Namespace) -> int:
    from workbench.extraction.draft_ops import draft_patch_fields
    try:
        payload = _load_json_arg(args.json, args.file, bool(args.stdin))
        if not isinstance(payload, dict):
            raise ValueError("patch payload must be a JSON object")
        ev = payload.pop("evidence", None)
        fields = payload.get("fields") if isinstance(payload.get("fields"), dict) else payload
        res = draft_patch_fields(
            Path.cwd(), code=args.code, fields=fields, evidence=ev,
            draft_rel=str(args.draft), readonly_guarded=_is_draft_readonly(),
        )
    except Exception as exc:  # noqa: BLE001
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2))
        return 1
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res.get("ok") or res.get("readonly_guarded") else 1


def cmd_draft_remove(args: argparse.Namespace) -> int:
    from workbench.extraction.draft_ops import draft_remove
    try:
        res = draft_remove(Path.cwd(), codes=args.code, draft_rel=str(args.draft), readonly_guarded=_is_draft_readonly())
    except ValueError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2))
        return 1
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res.get("ok") or res.get("readonly_guarded") else 1


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Ontology Builder Sandbox CLI (Loopback Bridge)")
    sub = p.add_subparsers(dest="cmd", required=True)

    # Top-level ergonomic commands (`search`, `fetch`, `papers`, `validate`)
    srch_p = sub.add_parser(
        "search",
        help="Parallel 4-source academic search and write/update canonical candidates.json",
    )
    srch_p.add_argument("--query", action="append", required=True, help="English academic search query")
    srch_p.add_argument("--limit", type=int, default=8)
    srch_p.add_argument("--append", action="store_true", help="Keep previous candidates when adding supplementary queries")
    srch_p.add_argument("--output", type=Path, default=Path("candidates.json"))
    srch_p.add_argument("--no-write-candidates", action="store_true")
    srch_p.set_defaults(func=cmd_search)

    f_p = sub.add_parser(
        "fetch",
        help="Fetch open-access fulltext into papers/<source_id>.md for selected candidates or explicit IDs",
    )
    f_p.add_argument("--selected", action="store_true", help="Fetch all selected candidates in candidates.json")
    f_p.add_argument("--candidate-id", action="append", help="Fetch specific candidate_id(s) from candidates.json")
    f_p.add_argument("--pmcid")
    f_p.add_argument("--doi")
    f_p.add_argument("--arxiv")
    f_p.add_argument("--oa-url")
    f_p.add_argument("--pdf-url")
    f_p.set_defaults(func=cmd_fetch)

    papers_p = sub.add_parser("papers", help="List ready fulltext papers in workspace papers/ & manifest")
    papers_p.set_defaults(func=cmd_lit_list)

    val_p = sub.add_parser("validate", help="Fast deterministic validation (G01-G10 + quote + G12/G13)")
    val_p.add_argument("--draft", type=Path, default=Path("draft.json"))
    val_p.add_argument("--target-module", default=None, help="Optional single module id (M1-M8)")
    val_p.add_argument("--target-modules", default=None, help="Optional comma-separated module ids (e.g. M1,M2,M5)")
    val_p.set_defaults(func=cmd_validate)

    # Baseline ontology inspection (`ont summary|search|show`)
    ont_p = sub.add_parser("ont", help="Inspect workspace baseline/ontology.json")
    ont_sub = ont_p.add_subparsers(dest="ont_cmd", required=True)

    s_sum = ont_sub.add_parser("summary", help="Show baseline counts, roots, major parent classes, and rules")
    s_sum.add_argument("--baseline", type=Path, default=_default_baseline_path())
    s_sum.set_defaults(func=cmd_ont_summary)

    s_srch = ont_sub.add_parser("search", help="Search baseline ontology terms by keywords")
    s_srch.add_argument("--query", required=True)
    s_srch.add_argument("--kind", choices=["all", "entity", "relation", "property", "parameter"], default="all")
    s_srch.add_argument("--limit", type=int, default=30)
    s_srch.add_argument("--baseline", type=Path, default=_default_baseline_path())
    s_srch.set_defaults(func=cmd_ont_search)

    s_show = ont_sub.add_parser("show", help="Show full definition of baseline code(s)")
    s_show.add_argument("--code", nargs="+", required=True)
    s_show.add_argument("--baseline", type=Path, default=_default_baseline_path())
    s_show.set_defaults(func=cmd_ont_show)

    # Backward-compatible subcommands (`lit list|search|fetch`, `review-draft`)
    lit_p = sub.add_parser("lit", help="Search and fetch open-access papers via host whitelist bridge")
    lit_sub = lit_p.add_subparsers(dest="lit_cmd", required=True)

    l_list = lit_sub.add_parser("list", help="List included papers in workspace literature-manifest.json")
    l_list.set_defaults(func=cmd_lit_list)

    l_srch = lit_sub.add_parser("search", help="Parallel 4-source search (raw bridge JSON)")
    l_srch.add_argument("--query", required=True)
    l_srch.add_argument("--limit", type=int, default=8)
    l_srch.set_defaults(func=cmd_lit_search)

    l_fetch = lit_sub.add_parser("fetch", help="Fetch JATS XML or OA PDF from whitelisted hosts")
    l_fetch.add_argument("--selected", action="store_true")
    l_fetch.add_argument("--candidate-id", action="append")
    l_fetch.add_argument("--pmcid")
    l_fetch.add_argument("--doi")
    l_fetch.add_argument("--arxiv")
    l_fetch.add_argument("--oa-url")
    l_fetch.add_argument("--pdf-url")
    l_fetch.set_defaults(func=cmd_fetch)

    rev_p = sub.add_parser("review-draft", help="Legacy full G01-G10 + G11 review-draft command for batch jobs")
    rev_p.add_argument("--draft", required=True, type=Path)
    rev_p.set_defaults(func=cmd_review_draft)

    # Atomic draft operations (`draft show | upsert | patch | remove`)
    dr_p = sub.add_parser("draft", help="Atomic read/upsert/patch/remove on workspace draft.json with instant G09 check")
    dr_sub = dr_p.add_subparsers(dest="draft_cmd", required=True)

    d_show = dr_sub.add_parser("show", help="Inspect current draft.json (full, --summary, or --code CODE...)")
    d_show.add_argument("--draft", type=Path, default=Path("draft.json"))
    d_show.add_argument("--code", nargs="+")
    d_show.add_argument("--summary", action="store_true")
    d_show.set_defaults(func=cmd_draft_show)

    d_up = dr_sub.add_parser("upsert", help="Atomically upsert single term or batch additions+evidence+analysis")
    d_up.add_argument("--draft", type=Path, default=Path("draft.json"))
    d_up.add_argument("--group", choices=list(GROUPS))
    d_up.add_argument("--json")
    d_up.add_argument("--file", type=Path)
    d_up.add_argument("--stdin", action="store_true")
    d_up.set_defaults(func=cmd_draft_upsert)

    d_pat = dr_sub.add_parser("patch", help="Surgically patch fields/evidence of one existing code in draft.json")
    d_pat.add_argument("--draft", type=Path, default=Path("draft.json"))
    d_pat.add_argument("--code", required=True)
    d_pat.add_argument("--json")
    d_pat.add_argument("--file", type=Path)
    d_pat.add_argument("--stdin", action="store_true")
    d_pat.set_defaults(func=cmd_draft_patch)

    d_rm = dr_sub.add_parser("remove", help="Atomically remove code(s) and cascade-clean evidence/dangling links")
    d_rm.add_argument("--draft", type=Path, default=Path("draft.json"))
    d_rm.add_argument("--code", nargs="+", required=True)
    d_rm.set_defaults(func=cmd_draft_remove)

    return p


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = build_parser()
    args = parser.parse_args()
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
