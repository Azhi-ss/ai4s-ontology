"""CLI entry point for bootstrap-data, import-draft, export-html, and verify-gate."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from workbench.actor import ActorContext
from workbench.config import get_settings
from workbench.governance.bootstrap import bootstrap_data_repo
from workbench.governance.release_service import collect_historical_codes
from workbench.governance.store import (
    read_draft_artifacts,
    read_release_atlas_html,
    read_release_bundle,
)
from workbench.meta_schema.diff_engine import compute_patch
from workbench.meta_schema.html_compiler import compile_offline_atlas_html
from workbench.meta_schema.structural_gate import evaluate_structural_gate
from workbench.plugin_host.bundle_importer import import_draft_from_path


def _default_actor(owner_name: str | None = None, owner_email: str | None = None) -> ActorContext:
    settings = get_settings()
    return ActorContext(
        name=owner_name or settings.owner_name,
        email=owner_email or settings.owner_email,
    )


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
    p_import.add_argument("--domain", required=True, help="Domain ID (e.g. lfp, alu, steel)")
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
    p_export.add_argument("--output", type=Path, required=True, help="Output HTML file path")
    p_export.add_argument("--data-dir", type=Path, default=settings.data_dir)

    p_gate = sub.add_parser("verify-gate", help="Run StructuralGate on an existing draft")
    p_gate.add_argument("--domain", required=True, help="Domain ID")
    p_gate.add_argument("--draft", required=True, help="Draft ID")
    p_gate.add_argument("--data-dir", type=Path, default=settings.data_dir)

    args = parser.parse_args(argv)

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
        bundle = read_release_bundle(args.data_dir, args.domain, args.version)
        html_text = read_release_atlas_html(args.data_dir, args.domain, bundle.version)
        if html_text is None:
            html_text = compile_offline_atlas_html(
                bundle, echarts_js_path=settings.echarts_bundle_path
            )
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(html_text, encoding="utf-8")
        print(
            json.dumps(
                {
                    "domain_id": args.domain,
                    "version": bundle.version,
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
