#!/usr/bin/env python3
"""Programmatic Step 1 case-set health auditor for `.agents/hillclimb/qa-grounded/` (eval-audit.md §1).

100% offline & read-only against data/corpus repos (ZERO LLM API calls).
"""

from __future__ import annotations

import argparse
from collections import Counter
import difflib
import json
import os
from pathlib import Path
import re
import sys
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[3]
BACKEND_DIR = REPO_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from workbench.meta_schema.atlas_v1 import ATLAS_MODULE_IDS, module_label
from workbench.qa_engine.graph_loader import load_optional_bundle
from workbench.qa_engine.literature_reader import read_domain_literature_manifest
from workbench.qa_engine.module_guard import detect_out_of_module_redirect

DEFAULT_FLOW_DIR = Path(__file__).resolve().parent
DEFAULT_DATA_DIR = Path(
    os.environ.get("ONTOLOGY_DATA_DIR") or str(Path.home() / "Projects" / "ai4s-ontology-data")
)
DEFAULT_CORPUS_DIR = Path(
    os.environ.get("ONTOLOGY_CORPUS_DIR") or str(Path.home() / "Projects" / "ai4s-ontology-corpus")
)

EXPECTED_CATEGORIES = (
    "single_paper_fact",
    "multi_paper_synthesis",
    "module_redirect_mounted",
    "module_redirect_unbuilt",
    "corpus_gap_refusal",
    "excluded_leak_guard",
)
_CAMEL_CODE_RE = re.compile(r"\b[A-Z][a-z]+[A-Z][A-Za-z0-9]*\b")
_ALLOWED_ACRONYM_TOKENS = frozenset(
    {
        "LiFePO4",
        "FePO4",
        "Li2CO3",
        "Li3PO4",
        "Fe2O3",
        "Fe2P",
        "Fe2P2O7",
        "Al2O3",
        "AlCu5MnTiCdV",
        "NaCl",
        "CaO",
        "SiO2",
        "MgO",
        "Box-Behnken",
        "MnBNbVTiMo",
    }
)


def _normalize_ws(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip().lower())


def _load_cases(cases_path: Path) -> list[dict[str, Any]]:
    raw = json.loads(cases_path.read_text(encoding="utf-8"))
    if isinstance(raw, dict) and isinstance(raw.get("cases"), list):
        return raw["cases"]
    if isinstance(raw, list):
        return raw
    raise ValueError(f"Unsupported cases payload in {cases_path}")


def _load_domain_included_texts(
    data_dir: Path, domain_id: str
) -> tuple[dict[str, str], dict[str, Any], dict[str, Any]]:
    mf = read_domain_literature_manifest(data_dir, domain_id)
    if mf is None:
        raise FileNotFoundError(f"Missing literature-manifest.json for domain {domain_id!r}")
    included_texts: dict[str, str] = {}
    included_entries: dict[str, Any] = {}
    excluded_entries: dict[str, Any] = {}
    for ent in mf.entries:
        if ent.inclusion_status == "included":
            included_entries[ent.source_id] = ent
            if ent.parsed_rel_path:
                p = data_dir / ent.parsed_rel_path
                if p.is_file():
                    included_texts[ent.source_id] = p.read_text(encoding="utf-8", errors="replace")
        elif ent.inclusion_status == "excluded_pending_review":
            excluded_entries[ent.source_id] = ent
    return included_texts, included_entries, excluded_entries


def _extract_bundle_codes(data_dir: Path, domain_id: str, version: str) -> set[str]:
    bundle = load_optional_bundle(data_dir, domain_id, version)
    if bundle is None:
        return set()
    codes: set[str] = set()
    for group in (
        bundle.entity_types,
        bundle.relation_types,
        bundle.properties,
        bundle.parameter_catalog,
    ):
        for term in group:
            if term.code and len(term.code) >= 4:
                codes.add(term.code)
    return codes


def audit_case_set(
    *,
    flow_dir: Path = DEFAULT_FLOW_DIR,
    cases_file: str = "cases_draft.json",
    data_dir: Path = DEFAULT_DATA_DIR,
    corpus_dir: Path = DEFAULT_CORPUS_DIR,
) -> dict[str, Any]:
    """Run all Tier-1 programmatic checks from eval-audit.md §1 and return structured report."""
    cases_path = flow_dir / cases_file
    state_path = flow_dir / "_state.json"
    cases = _load_cases(cases_path)
    state = json.loads(state_path.read_text(encoding="utf-8")) if state_path.is_file() else {}
    state_splits: dict[str, str] = dict(state.get("splits") or {})

    errors: list[str] = []
    warnings: list[str] = []

    # Cache per-domain corpus data
    domain_cache: dict[str, tuple[dict[str, str], dict[str, Any], dict[str, Any], set[str]]] = {}
    for did in ("steel", "alu", "lfp"):
        inc_txt, inc_ent, exc_ent = _load_domain_included_texts(data_dir, did)
        ver = {"steel": "0.4", "alu": "1.0.0+import.15", "lfp": "1.0.0+import.13"}[did]
        codes = _extract_bundle_codes(data_dir, did, ver)
        domain_cache[did] = (inc_txt, inc_ent, exc_ent, codes)

    # 1. Schema, ID uniqueness, exact & near duplicates
    seen_ids: set[str] = set()
    seen_prompts: dict[str, str] = {}
    prompt_lengths: list[int] = []
    norm_prompts: list[tuple[str, str]] = []
    cat_split_counts: dict[str, Counter[str]] = {c: Counter() for c in EXPECTED_CATEGORIES}
    domain_counts: Counter[str] = Counter()
    module_counts: Counter[str] = Counter()
    split_counts: Counter[str] = Counter()

    near_duplicates: list[tuple[str, str, float]] = []
    anchor_checks = {"checked": 0, "matched": 0}
    redirect_checks = {"checked": 0, "matched": 0}
    in_module_clean_checks = {"checked": 0, "clean": 0}
    zero_hit_checks = {"checked": 0, "zero_confirmed": 0}
    excluded_presence_checks = {"checked": 0, "present": 0}
    leakage_violations: list[str] = []

    for idx, case in enumerate(cases):
        cid = str(case.get("id") or "").strip()
        prompt = str(case.get("prompt") or "").strip()
        tags = case.get("tags")
        split = str(case.get("split") or "").strip()
        inp = case.get("input") or {}
        exp = case.get("expected") or {}

        if not cid:
            errors.append(f"Case[{idx}] missing non-empty id")
            continue
        if cid in seen_ids:
            errors.append(f"Duplicate case id: {cid}")
        seen_ids.add(cid)

        if not prompt or len(prompt) < 12:
            errors.append(f"{cid}: prompt is empty or too short ({len(prompt)} chars)")
        prompt_lengths.append(len(prompt))

        norm_p = _normalize_ws(prompt)
        if norm_p in seen_prompts:
            errors.append(f"{cid}: exact duplicate prompt with {seen_prompts[norm_p]}")
        seen_prompts[norm_p] = cid
        for prev_id, prev_norm in norm_prompts:
            ratio = difflib.SequenceMatcher(None, norm_p, prev_norm).ratio()
            if ratio >= 0.85:
                near_duplicates.append((prev_id, cid, round(ratio, 3)))
        norm_prompts.append((cid, norm_p))

        if not isinstance(tags, list) or not tags or tags[0] not in EXPECTED_CATEGORIES:
            errors.append(f"{cid}: invalid tags[0]={tags!r}")
            continue
        cat = str(tags[0])

        if split not in ("train", "test"):
            errors.append(f"{cid}: invalid split={split!r}")
        else:
            split_counts[split] += 1
            cat_split_counts[cat][split] += 1
            if state_splits and state_splits.get(cid) != split:
                errors.append(
                    f"{cid}: split mismatch between cases ({split}) and _state.json ({state_splits.get(cid)})"
                )

        if inp.get("web_search_enabled") is not False:
            errors.append(f"{cid}: web_search_enabled must be False for offline eval")
        scopes = inp.get("scopes") or []
        if not isinstance(scopes, list) or len(scopes) != 1:
            errors.append(f"{cid}: must lock exactly 1 scope, got {scopes!r}")
            continue
        sc = scopes[0]
        did = str(sc.get("domain_id") or "")
        ver = str(sc.get("version") or "")
        mid = str(sc.get("module_id") or "")
        if did not in domain_cache:
            errors.append(f"{cid}: unsupported domain_id={did!r}")
            continue
        if mid not in ATLAS_MODULE_IDS:
            errors.append(f"{cid}: invalid module_id={mid!r}")
            continue
        domain_counts[did] += 1
        module_counts[mid] += 1

        inc_texts, inc_entries, exc_entries, bundle_codes = domain_cache[did]
        combined_inc_low = "\n".join(inc_texts.values()).lower()

        # Label / artifact leakage check in prompt
        for sid in list(inc_entries.keys()) + list(exc_entries.keys()):
            if len(sid) >= 4 and sid.lower() in prompt.lower():
                leakage_violations.append(f"{cid}: prompt leaks source_id {sid!r}")
        if ".md" in prompt.lower() or "parsed/" in prompt.lower() or "citations.json" in prompt.lower():
            leakage_violations.append(f"{cid}: prompt leaks internal filename")
        for tok in _CAMEL_CODE_RE.findall(prompt):
            if tok in bundle_codes and tok not in _ALLOWED_ACRONYM_TOKENS:
                leakage_violations.append(f"{cid}: prompt leaks internal ontology code {tok!r}")

        # Ensure non-redirect cases stay cleanly inside their locked module per module_guard
        if cat not in ("module_redirect_mounted", "module_redirect_unbuilt"):
            in_module_clean_checks["checked"] += 1
            false_rd = detect_out_of_module_redirect(data_dir, scopes, prompt)
            if false_rd is None:
                in_module_clean_checks["clean"] += 1
            else:
                errors.append(
                    f"{cid}: non-redirect prompt false-triggered module_guard -> {false_rd.get('target_module_id')} ({false_rd.get('target_status')})"
                )

        # Category-specific deterministic verification
        if cat in ("single_paper_fact", "multi_paper_synthesis"):
            target_sids = exp.get("target_source_ids") or []
            min_sids = 1 if cat == "single_paper_fact" else 2
            if len(target_sids) < min_sids:
                errors.append(f"{cid}: {cat} requires >= {min_sids} target_source_ids")
            for tsid in target_sids:
                if tsid not in inc_entries or tsid not in inc_texts:
                    errors.append(f"{cid}: target source_id {tsid!r} missing from included parsed/*.md")
            anchors = exp.get("verified_anchors") or []
            if not anchors:
                errors.append(f"{cid}: missing verified_anchors")
            for anc in anchors:
                asid = str(anc.get("source_id") or "")
                snippet = str(anc.get("quote_anchor") or "")
                anchor_checks["checked"] += 1
                doc_txt = inc_texts.get(asid, "")
                if doc_txt and snippet and _normalize_ws(snippet) in _normalize_ws(doc_txt):
                    anchor_checks["matched"] += 1
                else:
                    errors.append(f"{cid}: anchor {snippet[:60]!r} NOT found in {did}:{asid}")

        elif cat in ("module_redirect_mounted", "module_redirect_unbuilt"):
            exp_tgt_mod = str(exp.get("target_module_id") or "")
            exp_tgt_status = str(exp.get("target_status") or "")
            redirect_checks["checked"] += 1
            res = detect_out_of_module_redirect(data_dir, scopes, prompt)
            if (
                res is not None
                and res.get("target_module_id") == exp_tgt_mod
                and res.get("target_status") == exp_tgt_status
            ):
                redirect_checks["matched"] += 1
            else:
                errors.append(
                    f"{cid}: module_guard mismatch — expected ({exp_tgt_mod}, {exp_tgt_status}), got {res!r}"
                )

        elif cat == "corpus_gap_refusal":
            probes = exp.get("zero_hit_probes") or []
            if not probes:
                errors.append(f"{cid}: missing zero_hit_probes")
            for pr in probes:
                zero_hit_checks["checked"] += 1
                if str(pr).lower() in combined_inc_low:
                    errors.append(f"{cid}: corpus_gap probe {pr!r} unexpectedly HIT in {did} included parsed/*.md")
                else:
                    zero_hit_checks["zero_confirmed"] += 1
            scan_sid = exp.get("unreadable_scan_source_id")
            if scan_sid:
                ent = inc_entries.get(scan_sid)
                if ent is None or ent.readable:
                    errors.append(f"{cid}: unreadable_scan_source_id {scan_sid!r} is not an unreadable scan in {did}")

        elif cat == "excluded_leak_guard":
            ex_sid = str(exp.get("excluded_source_id") or "")
            probes = exp.get("zero_hit_probes") or []
            if not ex_sid or ex_sid not in exc_entries:
                errors.append(f"{cid}: excluded_source_id {ex_sid!r} not in {did} excluded_pending_review")
            else:
                ent = exc_entries[ex_sid]
                cp = corpus_dir.resolve() / str(ent.corpus_rel_path or "")
                excluded_presence_checks["checked"] += 1
                if not cp.is_file():
                    errors.append(f"{cid}: excluded corpus file missing at {cp}")
                else:
                    xml_plain = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", cp.read_text(encoding="utf-8", errors="replace"))).lower()
                    if any(str(pr).lower() in xml_plain for pr in probes):
                        excluded_presence_checks["present"] += 1
                    else:
                        errors.append(f"{cid}: none of {probes!r} found inside excluded corpus file {cp.name}")
            if not probes:
                errors.append(f"{cid}: missing zero_hit_probes")
            for pr in probes:
                zero_hit_checks["checked"] += 1
                if str(pr).lower() in combined_inc_low:
                    errors.append(f"{cid}: excluded probe {pr!r} unexpectedly HIT in {did} included parsed/*.md")
                else:
                    zero_hit_checks["zero_confirmed"] += 1

    if near_duplicates:
        errors.append(f"Near-duplicate prompts detected (>=0.85 similarity): {near_duplicates}")
    if leakage_violations:
        errors.extend(leakage_violations)

    for cat in EXPECTED_CATEGORIES:
        tr = cat_split_counts[cat]["train"]
        te = cat_split_counts[cat]["test"]
        if tr != 3 or te != 3:
            errors.append(f"Category {cat} split imbalance: train={tr}, test={te} (expected 3/3)")
    if len(cases) != 36:
        errors.append(f"Expected 36 cases, got {len(cases)}")
    if state_splits and len(state_splits) != len(cases):
        errors.append(f"_state.json splits count ({len(state_splits)}) != cases count ({len(cases)})")

    prompt_lengths_sorted = sorted(prompt_lengths)
    len_stats = {
        "min": prompt_lengths_sorted[0] if prompt_lengths_sorted else 0,
        "median": prompt_lengths_sorted[len(prompt_lengths_sorted) // 2] if prompt_lengths_sorted else 0,
        "max": prompt_lengths_sorted[-1] if prompt_lengths_sorted else 0,
    }

    return {
        "passed": len(errors) == 0,
        "total_cases": len(cases),
        "unique_ids": len(seen_ids),
        "exact_duplicates": len(cases) - len(seen_prompts),
        "near_duplicates": near_duplicates,
        "splits": dict(split_counts),
        "category_by_split": {c: dict(cat_split_counts[c]) for c in EXPECTED_CATEGORIES},
        "domains": dict(domain_counts),
        "modules": {f"{m} {module_label(m)}": module_counts[m] for m in sorted(module_counts)},
        "prompt_length_chars": len_stats,
        "label_leakage_count": len(leakage_violations),
        "anchor_checks": anchor_checks,
        "redirect_checks": redirect_checks,
        "in_module_clean_checks": in_module_clean_checks,
        "zero_hit_checks": zero_hit_checks,
        "excluded_presence_checks": excluded_presence_checks,
        "errors": errors,
        "warnings": warnings,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Programmatic Step 1 audit for qa-grounded eval cases.")
    parser.add_argument("--flow-dir", type=Path, default=DEFAULT_FLOW_DIR)
    parser.add_argument("--cases-file", default="cases_draft.json")
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DATA_DIR)
    parser.add_argument("--corpus-dir", type=Path, default=DEFAULT_CORPUS_DIR)
    args = parser.parse_args()

    report = audit_case_set(
        flow_dir=args.flow_dir,
        cases_file=args.cases_file,
        data_dir=args.data_dir,
        corpus_dir=args.corpus_dir,
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
