"""CLI entry point for bootstrap-data, build-corpus, import-draft, export-html, verify-gate, and query."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from workbench.actor import ActorContext
from workbench.cli_query import _handle_query_command
from workbench.config import WorkbenchSettings, get_settings
from workbench.corpus import annotate_all_published_releases, build_all_corpus_artifacts
from workbench.governance.bootstrap import bootstrap_data_repo
from workbench.governance.release_service import collect_historical_codes
from workbench.governance.store import (
    list_domains,
    load_domain_parsed_docs,
    read_draft_artifacts,
    read_literature_manifest,
    read_release_atlas_html,
    read_release_bundle,
)
from workbench.meta_schema.diff_engine import compute_patch
from workbench.meta_schema.html_compiler import compile_offline_atlas_html
from workbench.meta_schema.structural_gate import evaluate_structural_gate
from workbench.plugin_host.bundle_importer import import_draft_from_path


def _default_actor(
    owner_name: str | None = None, owner_email: str | None = None
) -> ActorContext:
    settings = get_settings()
    return ActorContext(
        name=owner_name or settings.owner_name,
        email=owner_email or settings.owner_email,
    )


def register_query_subparser(
    sub: argparse._SubParsersAction[argparse.ArgumentParser],
    settings: WorkbenchSettings,
) -> None:
    # Read-only query helpers for the sandboxed FreeHand bash harness
    p_query = sub.add_parser("query", help="Read-only ontology query helpers")
    q_sub = p_query.add_subparsers(dest="query_action", required=True)

    q_domains = q_sub.add_parser("domains", help="List domains and maturity")
    q_domains.add_argument("--full", action="store_true", help="Pretty-print full output")
    q_domains.add_argument("--data-dir", type=Path, default=settings.data_dir)

    q_search = q_sub.add_parser("search", help="Search ontology terms")
    q_search.add_argument("--domain", required=True)
    q_search.add_argument("--q", required=True)
    q_search.add_argument("--version", type=str, default=None)
    q_search.add_argument("--limit", type=int, default=10)
    q_search.add_argument("--full", action="store_true", help="Return full untruncated fields")
    q_search.add_argument("--data-dir", type=Path, default=settings.data_dir)

    q_detail = q_sub.add_parser("detail", help="Get term definition, relations, and quotes")
    q_detail.add_argument("--domain", required=True)
    q_detail.add_argument("--term", required=True)
    q_detail.add_argument("--version", type=str, default=None)
    q_detail.add_argument("--full", action="store_true", help="Return all relations, quotes, and fields")
    q_detail.add_argument("--data-dir", type=Path, default=settings.data_dir)

    q_paths = q_sub.add_parser("paths", help="Find recorded associations and optional schema constraints")
    q_paths.add_argument("--domain", required=True)
    q_paths.add_argument("--start", required=True)
    q_paths.add_argument("--target", type=str, default=None)
    q_paths.add_argument("--stage", type=str, default=None)
    q_paths.add_argument("--max-hops", type=int, default=6)
    q_paths.add_argument("--version", type=str, default=None)
    q_paths.add_argument(
        "--include-schema",
        action="store_true",
        help="Include schema-layer domain/range constraint paths inside paths[]",
    )
    q_paths.add_argument("--full", action="store_true", help="Return full path node objects")
    q_paths.add_argument("--data-dir", type=Path, default=settings.data_dir)

    q_samples = q_sub.add_parser("samples", help="Query real paper extraction samples")
    q_samples.add_argument("--domain", required=True)
    q_samples.add_argument("--q", type=str, default=None, help="Optional filter keyword")
    q_samples.add_argument("--version", type=str, default=None)
    q_samples.add_argument("--full", action="store_true", help="Return untruncated quotes")
    q_samples.add_argument("--data-dir", type=Path, default=settings.data_dir)

    q_gaps = q_sub.add_parser("gaps", help="List maturity and factual gaps")
    q_gaps.add_argument("--domain", required=True)
    q_gaps.add_argument("--stage", type=str, default=None)
    q_gaps.add_argument("--version", type=str, default=None)
    q_gaps.add_argument("--full", action="store_true", help="Return full gap details")
    q_gaps.add_argument("--data-dir", type=Path, default=settings.data_dir)

    q_rules = q_sub.add_parser("rules", help="Read domain-rules.txt")
    q_rules.add_argument("--domain", required=True)
    q_rules.add_argument("--version", type=str, default=None)
    q_rules.add_argument("--full", action="store_true", help="Return untruncated rules text")
    q_rules.add_argument("--data-dir", type=Path, default=settings.data_dir)

    q_papers = q_sub.add_parser(
        "papers",
        help="List or search included domain literature manifests and parsed fulltext Markdowns",
    )
    q_papers.add_argument("--domain", type=str, default=None, help="Domain ID (defaults to locked scopes)")
    q_papers.add_argument("--version", type=str, default=None)
    q_papers.add_argument("--q", type=str, default=None, help="Keyword, phrase, title, or DOI query")
    q_papers.add_argument("--term", "--concept", dest="term", type=str, default=None, help="Filter by ontology concept code or name")
    q_papers.add_argument("--source-id", dest="source_id", type=str, default=None, help="Filter by source_id or code_number")
    q_papers.add_argument("--doi", type=str, default=None, help="Filter by DOI")
    q_papers.add_argument("--limit", type=int, default=12)
    q_papers.add_argument("--full", action="store_true", help="Return untruncated context snippets")
    q_papers.add_argument("--data-dir", type=Path, default=settings.data_dir)

    q_paper = q_sub.add_parser(
        "paper",
        help="Read TOC or verbatim sections/paragraphs/pages of an included paper",
    )
    q_paper.add_argument("--domain", required=True, help="Domain ID")
    q_paper.add_argument("--source-id", "--id", dest="source_id", required=True, help="Included paper source_id, alias, code_number, or DOI")
    q_paper.add_argument("--version", type=str, default=None)
    q_paper.add_argument("--toc", action="store_true", help="Return only metadata and section/page table of contents")
    q_paper.add_argument("--section", type=str, default=None, help="Filter by section heading")
    q_paper.add_argument("--paragraphs", "--para", dest="paragraphs", type=str, default=None, help="Paragraph range (e.g. '¶1-¶5' or '3')")
    q_paper.add_argument("--page", type=str, default=None, help="Physical PDF page or range (e.g. '4' or '4-6')")
    q_paper.add_argument("--location", type=str, default=None, help="Canonical location string (e.g. 'Results ¶1' or '物理第4页 ¶2')")
    q_paper.add_argument("--quote", type=str, default=None, help="Locate block containing verbatim quote substring")
    q_paper.add_argument("--window", type=int, default=1, help="Context paragraph window around target location/quote")
    q_paper.add_argument("--full", action="store_true", help="Return all matching blocks without truncation")
    q_paper.add_argument("--data-dir", type=Path, default=settings.data_dir)


def main(argv: list[str] | None = None) -> int:
    settings = get_settings()
    parser = argparse.ArgumentParser(prog="workbench.cli", description="Ontology Workbench CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    p_boot = sub.add_parser("bootstrap-data", help="Bootstrap ontology-workbench-data from materials")
    p_boot.add_argument(
        "--materials-dir",
        type=Path,
        default=Path.home() / ".orca" / "bots" / "ontology-workbench" / "materials",
    )
    p_boot.add_argument("--data-dir", type=Path, default=settings.data_dir)
    p_boot.add_argument("--owner", type=str, default=None)
    p_boot.add_argument("--email", type=str, default=None)

    p_corpus = sub.add_parser(
        "build-corpus",
        help="Build literature alignment manifests, included parsed Markdowns, and derived release evidence annotations",
    )
    p_corpus.add_argument(
        "--corpus-dir",
        type=Path,
        default=settings.corpus_dir,
    )
    p_corpus.add_argument("--data-dir", type=Path, default=settings.data_dir)
    p_corpus.add_argument(
        "--domains",
        nargs="*",
        default=None,
        help="Domains to build (defaults to all domains registered in data-dir)",
    )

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

    register_query_subparser(sub, settings)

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

    if args.command == "build-corpus":
        doms = (
            tuple(str(d) for d in args.domains)
            if args.domains
            else tuple(str(d["id"]) for d in list_domains(args.data_dir))
        )
        manifests = build_all_corpus_artifacts(
            corpus_dir=args.corpus_dir,
            data_dir=args.data_dir,
            domains=doms,
        )
        annotations = annotate_all_published_releases(
            data_dir=args.data_dir,
            domains=doms,
        )
        summary_out = {
            did: {
                "manifest_summary": manifests[did].summary,
                "unaligned_sources": [
                    u.model_dump(mode="json") for u in manifests[did].unaligned_sources
                ],
                "annotation_summary": annotations[did]["summary"],
            }
            for did in doms
        }
        print(json.dumps(summary_out, ensure_ascii=False, indent=2))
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
        manifest = read_literature_manifest(args.data_dir, args.domain)
        parsed_docs = load_domain_parsed_docs(args.data_dir, args.domain, manifest)
        report = evaluate_structural_gate(
            baseline,
            patch,
            merged,
            historical_codes=historical,
            package_codes=draft.declared_upserted_codes(),
            modeling_notes=draft.modeling_notes,
            literature_manifest=manifest,
            parsed_docs=parsed_docs,
        )
        print(json.dumps(report.model_dump(mode="json"), ensure_ascii=False, indent=2))
        return 0 if report.passed else 1

    return 2


if __name__ == "__main__":
    sys.exit(main())
