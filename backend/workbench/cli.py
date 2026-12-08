"""CLI entry point for bootstrap-data, import-draft, export-html, verify-gate, and read-only query."""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path
from typing import Any

from workbench.actor import ActorContext
from workbench.config import get_settings
from workbench.governance.bootstrap import bootstrap_data_repo
from workbench.governance.maturity_gaps import extract_factual_gaps, resolve_term_stages
from workbench.governance.release_service import collect_historical_codes
from workbench.governance.store import (
    domain_dir,
    get_sqlite_path,
    list_domains,
    read_draft_artifacts,
    read_maturity,
    read_release_atlas_html,
    read_release_bundle,
    read_release_rules,
    read_stage_mapping,
)
from workbench.meta_schema.diff_engine import compute_patch
from workbench.meta_schema.html_compiler import compile_offline_atlas_html
from workbench.meta_schema.structural_gate import evaluate_structural_gate
from workbench.plugin_host.bundle_importer import import_draft_from_path
from workbench.qa_engine.graph_explorer import (
    _iter_terms,
    _resolve_evidence_list,
    find_relation_paths,
    resolve_term_code,
    search_tbox,
)


def _default_actor(
    owner_name: str | None = None, owner_email: str | None = None
) -> ActorContext:
    settings = get_settings()
    return ActorContext(
        name=owner_name or settings.owner_name,
        email=owner_email or settings.owner_email,
    )


def _read_gap_states_readonly(
    data_dir: Path, domain_id: str
) -> dict[str, dict[str, Any]]:
    sqlite_path = get_sqlite_path(data_dir)
    if not sqlite_path.exists():
        return {}
    try:
        conn = sqlite3.connect(f"file:{sqlite_path}?mode=ro", uri=True, timeout=5.0)
    except sqlite3.Error:
        return {}
    try:
        rows = conn.execute(
            """
            SELECT gap_id, confirmation_state, linked_proposal_id, note, updated_by, updated_at
            FROM gap_states
            WHERE domain_id = ?
            """,
            (domain_id,),
        ).fetchall()
        out: dict[str, dict[str, Any]] = {}
        for r in rows:
            out[str(r[0])] = {
                "confirmation_state": str(r[1]),
                "linked_proposal_id": r[2],
                "note": r[3] or "",
                "updated_by": r[4] or "",
                "updated_at": r[5] or "",
            }
        return out
    except sqlite3.Error:
        return {}
    finally:
        conn.close()


def _handle_query_command(args: argparse.Namespace) -> int:
    data_dir: Path = args.data_dir
    action: str = args.query_action

    if action == "domains":
        rows: list[dict[str, Any]] = []
        for dom in list_domains(data_dir):
            did = str(dom["id"])
            maturity = read_maturity(data_dir, did)
            rows.append(
                {
                    "id": did,
                    "display_name": dom.get("display_name") or did,
                    "head_version": dom.get("head_version") or "",
                    "counts": dom.get("counts") or {},
                    "maturity": {
                        st: {"level": cell.level, "source_kind": cell.source_kind}
                        for st, cell in maturity.items()
                    },
                }
            )
        print(json.dumps({"domains": rows}, ensure_ascii=False, indent=2))
        return 0

    domain_id: str = args.domain
    bundle = read_release_bundle(data_dir, domain_id, args.version)
    sqlite_path = get_sqlite_path(data_dir)

    if action == "search":
        hits = search_tbox(
            sqlite_path if sqlite_path.exists() else None,
            bundle,
            args.q,
            limit=args.limit,
        )
        compact_hits = [
            {
                "code": h["code"],
                "name": h["name"],
                "kind": h["kind"],
                "module": h["module"],
                "definition": h["definition"],
                "units": h.get("units"),
                "datatype": h.get("datatype"),
                "source_note": h["source_note"],
                "evidence": h["evidence"],
            }
            for h in hits
        ]
        print(
            json.dumps(
                {
                    "domain_id": bundle.domain_id,
                    "version": bundle.version,
                    "query": args.q,
                    "total": len(compact_hits),
                    "hits": compact_hits,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    if action == "detail":
        code = resolve_term_code(
            bundle, args.term, sqlite_path if sqlite_path.exists() else None
        )
        if not code:
            print(
                json.dumps(
                    {
                        "found": False,
                        "domain_id": bundle.domain_id,
                        "version": bundle.version,
                        "query": args.term,
                    },
                    ensure_ascii=False,
                )
            )
            return 1
        spec = read_stage_mapping(data_dir, domain_id)
        stage_map = resolve_term_stages(bundle, spec).get("term_stages") or {}
        source_doi_by_id = {s.id: s.doi for s in bundle.sources if s.doi}
        active_by_code = {
            t.code: (k, t) for k, t in _iter_terms(bundle, include_deprecated=False)
        }
        kind, term = active_by_code[code]
        connected_rels = [
            {
                "code": r.code,
                "name": r.name,
                "source": r.source,
                "target": r.target,
            }
            for r in bundle.relation_types
            if r.lifecycle_status != "deprecated"
            and (code in r.source or code in r.target)
        ]
        attached_props = [
            {"code": p.code, "name": p.name, "kind": "attribute", "datatype": p.datatype}
            for p in bundle.properties
            if p.lifecycle_status != "deprecated" and code in p.owners
        ] + [
            {"code": p.code, "name": p.name, "kind": "parameter", "units": p.units}
            for p in bundle.parameter_catalog
            if p.lifecycle_status != "deprecated" and code in p.owners
        ]
        print(
            json.dumps(
                {
                    "found": True,
                    "domain_id": bundle.domain_id,
                    "version": bundle.version,
                    "code": term.code,
                    "name": term.name,
                    "kind": kind,
                    "module": term.module,
                    "stages": stage_map.get(term.code, []),
                    "definition": term.definition,
                    "why_needed": term.why_needed,
                    "parent": getattr(term, "parent", None),
                    "source_note": term.source_note,
                    "audit_status": term.audit_status,
                    "adoption_status": term.adoption_status,
                    "evidence": _resolve_evidence_list(term, source_doi_by_id),
                    "connected_relations": connected_rels[:15],
                    "attached_properties": attached_props[:15],
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    if action == "paths":
        spec = read_stage_mapping(data_dir, domain_id)
        stage_map = resolve_term_stages(bundle, spec).get("term_stages") or {}
        sx = sqlite_path if sqlite_path.exists() else None
        start_code = resolve_term_code(bundle, args.start, sx)
        if not start_code:
            print(
                json.dumps(
                    {
                        "domain_id": bundle.domain_id,
                        "version": bundle.version,
                        "paths": [],
                        "error": f"Start concept not found: {args.start}",
                    },
                    ensure_ascii=False,
                )
            )
            return 1
        target_code = resolve_term_code(bundle, args.target, sx) if args.target else None
        if args.target and not target_code:
            print(
                json.dumps(
                    {
                        "domain_id": bundle.domain_id,
                        "version": bundle.version,
                        "start_code": start_code,
                        "paths": [],
                        "error": f"Target concept not found: {args.target}",
                    },
                    ensure_ascii=False,
                )
            )
            return 0
        paths = find_relation_paths(
            bundle=bundle,
            start_code=start_code,
            target_code=target_code,
            target_stage_or_kind=args.stage,
            max_hops=args.max_hops,
            max_results=8,
            stage_assignments=stage_map,
        )
        print(
            json.dumps(
                {
                    "domain_id": bundle.domain_id,
                    "version": bundle.version,
                    "start_code": start_code,
                    "target_code": target_code,
                    "paths": paths,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    if action == "gaps":
        spec = read_stage_mapping(data_dir, domain_id)
        gap_states = _read_gap_states_readonly(data_dir, domain_id)
        all_gaps = extract_factual_gaps(domain_dir(data_dir, domain_id), bundle, spec, gap_states)
        maturity = read_maturity(data_dir, domain_id)
        filtered = [g for g in all_gaps if not args.stage or g.stage == args.stage]
        print(
            json.dumps(
                {
                    "domain_id": bundle.domain_id,
                    "version": bundle.version,
                    "maturity": {
                        st: cell.model_dump(mode="json")
                        for st, cell in maturity.items()
                        if not args.stage or st == args.stage
                    },
                    "total_gaps": len(filtered),
                    "gaps": [g.model_dump(mode="json") for g in filtered[:30]],
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    if action == "rules":
        rules_text = read_release_rules(data_dir, domain_id, bundle.version)
        print(rules_text)
        return 0

    return 2


def main(argv: list[str] | None = None) -> int:
    settings = get_settings()
    parser = argparse.ArgumentParser(prog="workbench.cli", description="Ontology Workbench CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    p_boot = sub.add_parser("bootstrap-data", help="Bootstrap ontology-workbench-data from materials")
    p_boot.add_argument(
        "--materials-dir",
        type=Path,
        default=Path("/Users/dp/.orca/bots/ontology-workbench/materials"),
    )
    p_boot.add_argument("--data-dir", type=Path, default=settings.data_dir)
    p_boot.add_argument("--owner", type=str, default=None)
    p_boot.add_argument("--email", type=str, default=None)

    p_import = sub.add_parser("import-draft", help="Import a TopicDraftBundle or export package")
    p_import.add_argument("--domain", required=True, help="Domain ID")
    p_import.add_argument("--source", type=Path, required=True, help="Path to JSON, ZIP, or directory")
    p_import.add_argument("--data-dir", type=Path, default=settings.data_dir)
    p_import.add_argument(
        "--mode",
        choices=["subgraph_upsert", "full_snapshot"],
        default=None,
    )
    p_import.add_argument("--draft-id", type=str, default=None)
    p_import.add_argument("--title", type=str, default=None)
    p_import.add_argument("--label", type=str, default=None)

    p_export = sub.add_parser("export-html", help="Export single-file offline atlas.html")
    p_export.add_argument("--domain", required=True, help="Domain ID")
    p_export.add_argument("--version", type=str, default=None, help="Release version (default HEAD)")
    p_export.add_argument("--draft", type=str, default=None, help="Draft ID to compile preview atlas.html")
    p_export.add_argument("--output", type=Path, required=True, help="Output HTML file path")
    p_export.add_argument("--data-dir", type=Path, default=settings.data_dir)

    p_gate = sub.add_parser("verify-gate", help="Run StructuralGate on an existing draft")
    p_gate.add_argument("--domain", required=True, help="Domain ID")
    p_gate.add_argument("--draft", required=True, help="Draft ID")
    p_gate.add_argument("--data-dir", type=Path, default=settings.data_dir)

    # Read-only query helpers for the sandboxed FreeHand bash harness
    p_query = sub.add_parser("query", help="Read-only ontology query helpers")
    q_sub = p_query.add_subparsers(dest="query_action", required=True)

    q_domains = q_sub.add_parser("domains", help="List domains and maturity")
    q_domains.add_argument("--data-dir", type=Path, default=settings.data_dir)

    q_search = q_sub.add_parser("search", help="Search ontology terms")
    q_search.add_argument("--domain", required=True)
    q_search.add_argument("--q", required=True)
    q_search.add_argument("--version", type=str, default=None)
    q_search.add_argument("--limit", type=int, default=15)
    q_search.add_argument("--data-dir", type=Path, default=settings.data_dir)

    q_detail = q_sub.add_parser("detail", help="Get term definition, relations, and quotes")
    q_detail.add_argument("--domain", required=True)
    q_detail.add_argument("--term", required=True)
    q_detail.add_argument("--version", type=str, default=None)
    q_detail.add_argument("--data-dir", type=Path, default=settings.data_dir)

    q_paths = q_sub.add_parser("paths", help="Find inheritance-aware multi-hop paths")
    q_paths.add_argument("--domain", required=True)
    q_paths.add_argument("--start", required=True)
    q_paths.add_argument("--target", type=str, default=None)
    q_paths.add_argument("--stage", type=str, default=None)
    q_paths.add_argument("--max-hops", type=int, default=6)
    q_paths.add_argument("--version", type=str, default=None)
    q_paths.add_argument("--data-dir", type=Path, default=settings.data_dir)

    q_gaps = q_sub.add_parser("gaps", help="List maturity and factual gaps")
    q_gaps.add_argument("--domain", required=True)
    q_gaps.add_argument("--stage", type=str, default=None)
    q_gaps.add_argument("--version", type=str, default=None)
    q_gaps.add_argument("--data-dir", type=Path, default=settings.data_dir)

    q_rules = q_sub.add_parser("rules", help="Read domain-rules.txt")
    q_rules.add_argument("--domain", required=True)
    q_rules.add_argument("--version", type=str, default=None)
    q_rules.add_argument("--data-dir", type=Path, default=settings.data_dir)

    args = parser.parse_args(argv)

    if args.command == "query":
        return _handle_query_command(args)

    if args.command == "bootstrap-data":
        actor = _default_actor(args.owner, args.email)
        result = bootstrap_data_repo(
            materials_dir=args.materials_dir,
            data_dir=args.data_dir,
            actor=actor,
            echarts_bundle_path=settings.echarts_bundle_path,
        )
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0

    if args.command == "import-draft":
        actor = _default_actor()
        res = import_draft_from_path(
            data_dir=args.data_dir,
            domain_id=args.domain,
            source_path=args.source,
            actor=actor,
            import_mode=args.mode,
            draft_id=args.draft_id,
            title=args.title,
            draft_label=args.label,
        )
        print(json.dumps(res.model_dump(mode="json"), ensure_ascii=False, indent=2))
        return 0 if res.gate_report.passed else 1

    if args.command == "export-html":
        if args.draft:
            draft, _, _ = read_draft_artifacts(args.data_dir, args.domain, args.draft)
            baseline = read_release_bundle(args.data_dir, args.domain, draft.baseline_version)
            _, merged = compute_patch(baseline, draft)
            preview_bundle = merged.model_copy(
                update={"version": f"{draft.baseline_version}+{draft.draft_label}"}
            )
            html_text = compile_offline_atlas_html(
                preview_bundle, echarts_js_path=settings.echarts_bundle_path
            )
            exported_version = preview_bundle.version
        else:
            bundle = read_release_bundle(args.data_dir, args.domain, args.version)
            html_text = read_release_atlas_html(args.data_dir, args.domain, bundle.version)
            if html_text is None:
                html_text = compile_offline_atlas_html(
                    bundle, echarts_js_path=settings.echarts_bundle_path
                )
            exported_version = bundle.version
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(html_text, encoding="utf-8")
        print(
            json.dumps(
                {
                    "domain_id": args.domain,
                    "version": exported_version,
                    "draft_id": args.draft,
                    "output": str(args.output),
                    "bytes": len(html_text.encode("utf-8")),
                },
                ensure_ascii=False,
            )
        )
        return 0

    if args.command == "verify-gate":
        draft, _, _ = read_draft_artifacts(args.data_dir, args.domain, args.draft)
        baseline = read_release_bundle(args.data_dir, args.domain, draft.baseline_version)
        patch, merged = compute_patch(baseline, draft)
        historical = collect_historical_codes(args.data_dir, args.domain)
        report = evaluate_structural_gate(
            baseline, patch, merged, historical_codes=historical
        )
        print(json.dumps(report.model_dump(mode="json"), ensure_ascii=False, indent=2))
        return 0 if report.passed else 1

    return 2


if __name__ == "__main__":
    sys.exit(main())
