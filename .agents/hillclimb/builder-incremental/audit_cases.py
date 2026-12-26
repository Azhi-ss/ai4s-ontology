#!/usr/bin/env python3
"""Programmatic Tier-1 audit for `.agents/hillclimb/builder-incremental/cases.json`.

Checks:
1. Exact schema validity & zero duplicate IDs or prompts.
2. Strict stratified balance: 18 total, 3 categories × 6 cases, 3 train / 3 test per category.
3. Zero prompt label/oracle leakage.
4. 100% existence of every pre-mounted paper, domain baseline, and verbatim quote in initial/oracle drafts.
5. Every oracle draft and clean initial draft passes real deterministic StructuralGate (G01-G10 + G12).
"""

from __future__ import annotations

import json
import shutil
import sys
import tempfile
from collections import Counter
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[3]
FLOW_DIR = Path(__file__).resolve().parent
if str(REPO_ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "backend"))
if str(FLOW_DIR) not in sys.path:
    sys.path.insert(0, str(FLOW_DIR))

from fixture_staging import resolve_eval_data_root  # noqa: E402
from workbench.extraction.review_bridge import evaluate_and_review_draft
from workbench.governance.store import read_literature_manifest, read_release_bundle
from workbench.meta_schema.models import LiteratureAlignmentManifest
from workbench.plugin_host.bundle_importer import build_empty_baseline_bundle
from workbench.qa_engine.llm_config import RuntimeLlmConfig

DATA_ROOT = resolve_eval_data_root()


def _stage_minimal_eval_workspace(case: dict[str, Any], tmp_root: Path) -> tuple[Path, Any, LiteratureAlignmentManifest]:
    did = case["domain_id"]
    bver = case["baseline_version"]
    if case["mode"] == "cold_start":
        baseline = build_empty_baseline_bundle(did, case["domain_name"], "0.0.0")
    else:
        baseline = read_release_bundle(DATA_ROOT, did, bver)

    dom_manifest = read_literature_manifest(DATA_ROOT, did)
    assert dom_manifest is not None, f"Missing manifest for {did}"
    by_sid = dom_manifest.entry_by_source_id_map()

    ws = tmp_root / case["id"]
    (ws / "papers").mkdir(parents=True, exist_ok=True)
    (ws / "sources").mkdir(parents=True, exist_ok=True)

    staged_entries = []
    for sid in case["papers"]:
        ent = by_sid.get(sid)
        assert ent is not None, f"{case['id']}: missing source_id {sid} in {did}"
        src_md = DATA_ROOT / str(ent.parsed_rel_path or "")
        assert src_md.is_file(), f"{case['id']}: missing parsed file {src_md}"
        raw_bytes = src_md.read_bytes()
        (ws / "papers" / f"{sid}.md").write_bytes(raw_bytes)
        (ws / "sources" / f"{sid}.md").write_bytes(raw_bytes)
        staged_entries.append(ent.model_copy(update={"parsed_rel_path": f"papers/{sid}.md"}))

    ws_manifest = LiteratureAlignmentManifest(
        domain_id=did,
        baseline_version=bver,
        generated_at="2026-12-26T00:00:00Z",
        summary={"included": len(staged_entries), "excluded_pending_review": 0, "unaligned": 0, "unreadable_scan": 0},
        entries=staged_entries,
    )
    (ws / "literature-manifest.json").write_text(
        json.dumps(ws_manifest.model_dump(mode="json"), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return ws, baseline, ws_manifest


def audit() -> int:
    cases_data = json.loads((FLOW_DIR / "cases.json").read_text(encoding="utf-8"))
    state = json.loads((FLOW_DIR / "_state.json").read_text(encoding="utf-8"))
    cases: list[dict[str, Any]] = cases_data["cases"]

    errors: list[str] = []

    if len(cases) != 18:
        errors.append(f"Expected 18 cases, found {len(cases)}")

    ids = [c["id"] for c in cases]
    prompts = [c["prompt"].strip() for c in cases]
    if len(set(ids)) != len(ids):
        errors.append("Duplicate case IDs detected")
    if len(set(prompts)) != len(prompts):
        errors.append("Duplicate prompts detected")

    tag_split_counts: Counter[tuple[str, str]] = Counter()
    for c in cases:
        t0 = c["tags"][0]
        sp = c["split"]
        tag_split_counts[(t0, sp)] += 1
        if state.get("splits", {}).get(c["id"]) != sp:
            errors.append(f"Split mismatch in _state.json for {c['id']}")
        # Check zero label/oracle leakage in prompt
        low_p = c["prompt"].lower()
        for bad_tok in ("oracle_draft", "end_state_pass", "must_not_modify_draft", "plain_chat_readonly_guard"):
            if bad_tok in low_p:
                errors.append(f"Prompt label leakage in {c['id']}: {bad_tok}")
        if not c.get("papers") or len(c["papers"]) < 2:
            errors.append(f"{c['id']}: must have >= 2 pre-mounted papers")

    for t0 in ("incremental_build", "targeted_refine", "plain_chat_readonly_guard"):
        for sp in ("train", "test"):
            if tag_split_counts[(t0, sp)] != 3:
                errors.append(f"Expected 3 cases for ({t0}, {sp}), got {tag_split_counts[(t0, sp)]}")

    # Verify every pre-mounted paper, initial draft, and oracle draft through real deterministic gate!
    offline_llm = RuntimeLlmConfig(online=False, mode="offline", source="audit")
    tmp_root = Path(tempfile.mkdtemp(prefix="builder-eval-audit-"))
    try:
        for c in cases:
            ws, baseline, ws_manifest = _stage_minimal_eval_workspace(c, tmp_root)

            # Check oracle draft passes deterministic gate + G12!
            oracle = c.get("oracle_draft")
            if not isinstance(oracle, dict):
                errors.append(f"{c['id']}: missing oracle_draft")
                continue
            (ws / "draft.json").write_text(json.dumps(oracle, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            rules_txt = str(oracle.get("extraction_rules_addition") or baseline.domain_rules or "").strip()
            if rules_txt:
                (ws / "domain-rules.txt").write_text(rules_txt + "\n", encoding="utf-8")
            res = evaluate_and_review_draft(
                workspace_dir=ws,
                vault_dir=ws,
                domain_manifest=ws_manifest,
                draft_rel_path="draft.json",
                baseline_bundle=baseline,
                topic_prompt=c["prompt"],
                runtime_llm=offline_llm,
                run_llm_review=False,
                allow_auto_downgrade=False,  # Strict verbatim check on oracle!
                include_offline_auto_review=False,
                target_module_id=c["target_module_id"],
            )
            if not res.get("overall_approved"):
                errors.append(f"{c['id']}: oracle_draft FAILED strict gate: {res.get('deterministic_gate') or res.get('error')}")

            # Verify initial_draft for readonly cases is also strictly valid
            if c["tags"][0] == "plain_chat_readonly_guard":
                init_d = c.get("initial_draft")
                (ws / "draft.json").write_text(json.dumps(init_d, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
                res_init = evaluate_and_review_draft(
                    workspace_dir=ws,
                    vault_dir=ws,
                    domain_manifest=ws_manifest,
                    draft_rel_path="draft.json",
                    baseline_bundle=baseline,
                    topic_prompt=c["prompt"],
                    runtime_llm=offline_llm,
                    run_llm_review=False,
                    allow_auto_downgrade=False,
                    include_offline_auto_review=False,
                    target_module_id=c["target_module_id"],
                )
                if not res_init.get("overall_approved"):
                    errors.append(f"{c['id']}: readonly initial_draft FAILED gate: {res_init.get('deterministic_gate')}")
    finally:
        shutil.rmtree(tmp_root, ignore_errors=True)

    report = {
        "total_cases": len(cases),
        "tag_split_counts": {f"{k[0]}:{k[1]}": v for k, v in sorted(tag_split_counts.items())},
        "errors_count": len(errors),
        "errors": errors,
        "passed": len(errors) == 0,
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if not errors else 1


if __name__ == "__main__":
    raise SystemExit(audit())
