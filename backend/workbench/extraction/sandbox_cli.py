#!/usr/bin/env python3
"""Stdlib-only sandbox CLI (`extraction_cli.py`) talking ONLY to the host loopback academic/review bridge."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import sys
from typing import Any
import urllib.error
import urllib.request

GROUPS = ("entity_types", "relation_types", "properties", "parameter_catalog")


def _bridge_post(route: str, payload: dict[str, Any], timeout_s: float = 120.0) -> dict[str, Any]:
    base_url = (os.environ.get("EXTRACTION_BRIDGE_URL") or "").rstrip("/")
    token = os.environ.get("EXTRACTION_BRIDGE_TOKEN") or ""
    if not base_url or not token:
        raise SystemExit(
            "ERROR: EXTRACTION_BRIDGE_URL / EXTRACTION_BRIDGE_TOKEN not configured in sandbox."
        )
    req = urllib.request.Request(
        f"{base_url}{route}",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        method="POST",
        headers={
            "Content-Type": "application/json; charset=utf-8",
            "Authorization": f"Bearer {token}",
        },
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
    if not path.is_file():
        raise SystemExit(f"ERROR: baseline ontology not found at {path}")
    return json.loads(path.read_text(encoding="utf-8"))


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


def cmd_lit_list(args: argparse.Namespace) -> int:
    mpath = Path("literature-manifest.json")
    if not mpath.is_file():
        print(
            json.dumps(
                {"entries": [], "note": "No literature-manifest.json yet."},
                ensure_ascii=False,
            )
        )
        return 0
    data = json.loads(mpath.read_text(encoding="utf-8"))
    entries = [
        {
            "source_id": e.get("source_id"),
            "code_number": e.get("code_number"),
            "doi": e.get("doi"),
            "title": e.get("title"),
            "inclusion_status": e.get("inclusion_status"),
            "parsed_rel_path": e.get("parsed_rel_path"),
        }
        for e in (data.get("entries") or [])
    ]
    print(json.dumps({"count": len(entries), "entries": entries}, ensure_ascii=False, indent=2))
    return 0


def cmd_lit_search(args: argparse.Namespace) -> int:
    res = _bridge_post("/lit/search", {"query": args.query, "limit": args.limit}, timeout_s=45.0)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res.get("ok") else 1


def cmd_lit_fetch(args: argparse.Namespace) -> int:
    if not any((args.pmcid, args.doi, args.arxiv, args.pdf_url)):
        raise SystemExit(
            "ERROR: lit fetch requires at least one of --pmcid / --doi / --arxiv / --pdf-url"
        )
    res = _bridge_post(
        "/lit/fetch",
        {
            "pmcid": args.pmcid,
            "doi": args.doi,
            "arxiv": args.arxiv,
            "pdf_url": args.pdf_url,
        },
        timeout_s=75.0,
    )
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res.get("ok") else 1


def cmd_review_draft(args: argparse.Namespace) -> int:
    res = _bridge_post("/review-draft", {"draft": str(args.draft)}, timeout_s=240.0)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res.get("overall_approved") else 2


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Ontology Extraction Sandbox CLI (Loopback Bridge)")
    sub = p.add_subparsers(dest="cmd", required=True)

    ont_p = sub.add_parser("ont", help="Inspect workspace baseline_ontology.json")
    ont_sub = ont_p.add_subparsers(dest="ont_cmd", required=True)

    s_sum = ont_sub.add_parser(
        "summary", help="Show baseline counts, roots, major parent classes, and rules"
    )
    s_sum.add_argument("--baseline", type=Path, default=Path("baseline_ontology.json"))
    s_sum.set_defaults(func=cmd_ont_summary)

    s_srch = ont_sub.add_parser("search", help="Search baseline ontology terms by keywords")
    s_srch.add_argument("--query", required=True, help="Keywords separated by spaces or |")
    s_srch.add_argument(
        "--kind",
        choices=["all", "entity", "relation", "property", "parameter"],
        default="all",
    )
    s_srch.add_argument("--limit", type=int, default=30)
    s_srch.add_argument("--baseline", type=Path, default=Path("baseline_ontology.json"))
    s_srch.set_defaults(func=cmd_ont_search)

    s_show = ont_sub.add_parser("show", help="Show full definition of baseline code(s)")
    s_show.add_argument("--code", nargs="+", required=True)
    s_show.add_argument("--baseline", type=Path, default=Path("baseline_ontology.json"))
    s_show.set_defaults(func=cmd_ont_show)

    lit_p = sub.add_parser(
        "lit", help="Search and fetch open-access academic papers via host whitelist bridge"
    )
    lit_sub = lit_p.add_subparsers(dest="lit_cmd", required=True)

    l_list = lit_sub.add_parser(
        "list", help="List included papers in workspace literature-manifest.json"
    )
    l_list.set_defaults(func=cmd_lit_list)

    l_srch = lit_sub.add_parser(
        "search",
        help="Parallel 4-source search (OpenAlex + Europe PMC + Crossref + arXiv)",
    )
    l_srch.add_argument("--query", required=True)
    l_srch.add_argument("--limit", type=int, default=8)
    l_srch.set_defaults(func=cmd_lit_search)

    l_fetch = lit_sub.add_parser(
        "fetch",
        help="Fetch JATS XML or OA PDF from whitelisted hosts, verify header, parse ¶n Markdown",
    )
    l_fetch.add_argument("--pmcid")
    l_fetch.add_argument("--doi")
    l_fetch.add_argument("--arxiv")
    l_fetch.add_argument("--pdf-url")
    l_fetch.set_defaults(func=cmd_lit_fetch)

    rev_p = sub.add_parser(
        "review-draft",
        help="Run StructuralGate (G01–G10 + G09 verbatim) + Studio build_bundle.py + G11 ontology-auto-review-v1",
    )
    rev_p.add_argument("--draft", required=True, type=Path)
    rev_p.set_defaults(func=cmd_review_draft)

    return p


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = build_parser()
    args = parser.parse_args()
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
