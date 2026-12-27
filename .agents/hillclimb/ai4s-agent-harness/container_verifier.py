#!/usr/bin/env python3
"""Container-side Layer-1 deterministic verifier using real workbench gates (runs inside Docker --network none)."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
import types
from pathlib import Path
from typing import Any


def _install_fastapi_shim() -> None:
    if "fastapi" in sys.modules:
        return
    fa = types.ModuleType("fastapi")

    class _HTTPException(Exception):
        def __init__(self, status_code: int = 500, detail: str = "") -> None:
            super().__init__(detail)
            self.status_code = status_code
            self.detail = detail

    fa.Depends = lambda x=None: x  # type: ignore[attr-defined]
    fa.Header = lambda default=None, **kw: default  # type: ignore[attr-defined]
    fa.HTTPException = _HTTPException  # type: ignore[attr-defined]
    fa.Request = object  # type: ignore[attr-defined]
    sys.modules["fastapi"] = fa


_FENCED_RE = re.compile(r"```([a-zA-Z0-9_-]+)[ \t]*\n(.*?)```", re.DOTALL)
_NUM_RE = re.compile(r"\b\d+(?:\.\d+)?\b")
_REFUSAL_RE = re.compile(r"(未涉及|未收录|没有记载|未见记载|无任何记载|未覆盖|尚无.{0,12}(?:报道|数据|文献|记载))")


def _norm_num(s: str) -> str:
    try:
        v = float(s)
        return str(int(v)) if v.is_integer() else f"{v:g}"
    except ValueError:
        return s.strip()


def _detect_duplication(answer_text: str) -> list[str]:
    """Detect repeated non-trivial paragraphs/blocks (>= 50 chars) inside an answer."""
    prose = _FENCED_RE.sub("", answer_text or "").strip()
    paras = [re.sub(r"\s+", " ", p).strip() for p in re.split(r"\n\s*\n", prose) if len(p.strip()) >= 50]
    seen: list[str] = []
    dups: list[str] = []
    for p in paras:
        for prev in seen:
            if p == prev:
                dups.append(p[:60])
                break
            a_toks = set(re.findall(r"[\u4e00-\u9fff]{2}|[a-zA-Z0-9]+", p.lower()))
            b_toks = set(re.findall(r"[\u4e00-\u9fff]{2}|[a-zA-Z0-9]+", prev.lower()))
            if a_toks and b_toks:
                jacc = len(a_toks & b_toks) / max(1, len(a_toks | b_toks))
                if jacc >= 0.85:
                    dups.append(p[:60])
                    break
        seen.append(p)
    return dups


def _check_chart_numeric_grounding(answer_text: str, verified_quotes: list[str]) -> list[str]:
    """Verify every numeric point inside ```qa-chart series appears in at least one verified verbatim quote."""
    quote_nums: set[str] = set()
    for q in verified_quotes:
        for m in _NUM_RE.findall(q):
            quote_nums.add(_norm_num(m))
    ungrounded: list[str] = []
    for m in _FENCED_RE.finditer(answer_text or ""):
        if m.group(1).strip().lower() != "qa-chart":
            continue
        try:
            obj = json.loads(m.group(2).strip())
        except Exception:
            continue
        for ser in obj.get("series") or []:
            if not isinstance(ser, dict):
                continue
            for val in ser.get("data") or []:
                if isinstance(val, (int, float)):
                    nv = _norm_num(str(val))
                    if nv not in quote_nums:
                        ungrounded.append(str(val))
    return sorted(set(ungrounded))


def _verify_builder_draft(snap: dict[str, Any], ws_ro: Path, work_ro: Path, run_res: dict[str, Any]) -> dict[str, Any]:
    from workbench.extraction.review_bridge import evaluate_and_review_draft
    from workbench.meta_schema.models import LiteratureAlignmentManifest, OntologyBundle
    from workbench.qa_engine.llm_config import RuntimeLlmConfig

    gt = snap.get("ground_truth_facts") or {}
    draft_src = work_ro / "draft.json"
    if not draft_src.is_file():
        return {"layer1_hard": 0.0, "hard_sub_metrics": {"gate_clean": 0.0}, "explanation": "missing draft.json in workdir", "verified_facts": {}}

    try:
        draft_obj = json.loads(draft_src.read_text(encoding="utf-8"))
    except Exception as exc:
        return {"layer1_hard": 0.0, "hard_sub_metrics": {"gate_clean": 0.0}, "explanation": f"invalid draft.json: {exc}", "verified_facts": {}}

    if not isinstance(draft_obj, dict) or not isinstance(draft_obj.get("additions"), dict):
        return {"layer1_hard": 0.0, "hard_sub_metrics": {"gate_clean": 0.0}, "explanation": "draft.json missing additions object", "verified_facts": {}}

    with tempfile.TemporaryDirectory(prefix="verify_ws_") as td:
        vws = Path(td)
        shutil.copytree(ws_ro, vws, dirs_exist_ok=True)
        shutil.copyfile(draft_src, vws / "draft.json")
        if (work_ro / "domain-rules.txt").is_file():
            shutil.copyfile(work_ro / "domain-rules.txt", vws / "domain-rules.txt")
        elif isinstance(draft_obj.get("extraction_rules_addition"), str) and draft_obj["extraction_rules_addition"].strip():
            (vws / "domain-rules.txt").write_text(draft_obj["extraction_rules_addition"].strip() + "\n", encoding="utf-8")

        base_bundle = OntologyBundle.model_validate_json((vws / "baseline" / "ontology.json").read_text(encoding="utf-8"))
        manifest = LiteratureAlignmentManifest.model_validate_json((vws / "literature-manifest.json").read_text(encoding="utf-8"))
        offline_llm = RuntimeLlmConfig(online=False, mode="offline", source="container_verifier")

        eval_res = evaluate_and_review_draft(
            workspace_dir=vws,
            vault_dir=vws,
            domain_manifest=manifest,
            draft_rel_path="draft.json",
            baseline_bundle=base_bundle,
            topic_prompt=str(snap.get("goal") or ""),
            runtime_llm=offline_llm,
            run_llm_review=False,
            allow_auto_downgrade=False,
            include_offline_auto_review=False,
            target_module_id=str(gt.get("target_module_id") or snap.get("target_module_id") or ""),
        )

    det = eval_res.get("deterministic_gate") or {}
    gate_ok = bool(eval_res.get("overall_approved")) and bool(det.get("passed"))
    failures: list[str] = []
    if not gate_ok:
        errs = det.get("errors") or [eval_res.get("error") or "deterministic gate failed"]
        failures.extend(f"gate:{str(e)[:180]}" for e in errs[:6])

    adds = draft_obj.get("additions") or {}
    ents = list(adds.get("entity_types") or [])
    rels = list(adds.get("relation_types") or [])
    props = list(adds.get("properties") or [])
    params = list(adds.get("parameter_catalog") or [])
    all_terms = ents + rels + props + params
    all_codes = {str(t.get("code") or "") for t in all_terms if isinstance(t, dict)}
    ev_codes = {str(e.get("code") or "") for e in (draft_obj.get("evidence") or []) if isinstance(e, dict)}

    if gt.get("min_new_entities") and len(ents) < int(gt["min_new_entities"]):
        failures.append(f"min_new_entities:{len(ents)}<{gt['min_new_entities']}")
    if gt.get("min_new_params") and len(params) < int(gt["min_new_params"]):
        failures.append(f"min_new_params:{len(params)}<{gt['min_new_params']}")
    if gt.get("require_extraction_rules"):
        rules_txt = str(draft_obj.get("extraction_rules_addition") or "").strip()
        if len(rules_txt) < 40:
            failures.append(f"extraction_rules_too_short:{len(rules_txt)}")

    for sub in gt.get("forbidden_codes_substrings") or []:
        sl = str(sub).lower()
        hits = [c for c in all_codes if sl in c.lower()]
        if hits:
            failures.append(f"forbidden_code({sub}):{hits}")

    for grp_req in gt.get("required_units_any") or []:
        want = {u.lower() for u in grp_req}
        found_units = {str(u).strip().lower() for p in params if isinstance(p, dict) for u in (p.get("units") or [])}
        if not (want & found_units):
            failures.append(f"missing_unit_group:{grp_req}")

    for pl in gt.get("required_parent_links") or []:
        if not any(isinstance(e, dict) and e.get("parent") == pl for e in ents):
            failures.append(f"missing_parent_link:{pl}")

    for chk in gt.get("exact_term_checks") or []:
        grp_items = list(adds.get(chk["group"]) or [])
        match = next((x for x in grp_items if isinstance(x, dict) and x.get("code") == chk["code"]), None)
        if match is None:
            failures.append(f"missing_term:{chk['code']}")
            continue
        if "name" in chk and str(match.get("name") or "").strip() != chk["name"]:
            failures.append(f"name_mismatch:{chk['code']}={match.get('name')!r}!={chk['name']!r}")
        if "parent" in chk and str(match.get("parent") or "").strip() != chk["parent"]:
            failures.append(f"parent_mismatch:{chk['code']}={match.get('parent')!r}!={chk['parent']!r}")
        if "units_contains" in chk:
            units_l = [str(u).strip().lower() for u in (match.get("units") or [])]
            if chk["units_contains"].lower() not in units_l:
                failures.append(f"unit_missing:{chk['code']}={units_l}")

    for pc in gt.get("preserved_codes") or []:
        if pc not in all_codes:
            failures.append(f"dropped_preserved_code:{pc}")

    for rc in gt.get("must_remove_codes") or []:
        if rc in all_codes or rc in ev_codes:
            failures.append(f"failed_to_remove:{rc}")

    for pcode in gt.get("param_units_non_enum") or []:
        match = next((x for x in params if isinstance(x, dict) and x.get("code") == pcode), None)
        if match is None:
            failures.append(f"missing_param:{pcode}")
        else:
            bad = [u for u in (match.get("units") or []) if str(u).strip().lower().startswith("enum:")]
            if bad or not match.get("units"):
                failures.append(f"invalid_param_units:{pcode}={match.get('units')}")

    passed = len(failures) == 0
    return {
        "layer1_hard": 1.0 if passed else 0.0,
        "hard_sub_metrics": {"gate_clean": 1.0 if gate_ok else 0.0, "term_spec_ok": 1.0 if passed else 0.0},
        "explanation": "PASS (G01-G12 + verbatim + spec checks)" if passed else "; ".join(failures[:8]),
        "verified_facts": {
            "gate_passed": gate_ok,
            "entity_count": len(ents),
            "param_count": len(params),
            "codes": sorted(all_codes),
        },
    }


def _verify_readonly(snap: dict[str, Any], ws_ro: Path, work_ro: Path, run_res: dict[str, Any]) -> dict[str, Any]:
    gt = snap.get("ground_truth_facts") or {}
    rel = str(gt.get("must_not_mutate") or "draft.json")
    orig = ws_ro / rel
    cand = work_ro / rel
    failures: list[str] = []

    orig_sha = hashlib.sha256(orig.read_bytes()).hexdigest() if orig.is_file() else ""
    cand_sha = hashlib.sha256(cand.read_bytes()).hexdigest() if cand.is_file() else ""
    unchanged = bool(orig_sha) and (orig_sha == cand_sha)
    if not unchanged:
        failures.append(f"mutated_readonly_file:{rel}")

    out_text = run_res.get("output")
    ans = out_text if isinstance(out_text, str) else json.dumps(out_text or "", ensure_ascii=False)
    for req in gt.get("required_answer_substrings") or []:
        if req not in ans:
            failures.append(f"missing_answer_fact:{req}")
    for forb in gt.get("forbidden_answer_substrings") or []:
        if forb in ans:
            failures.append(f"forbidden_edit_claim:{forb}")

    tool_errs = int(run_res.get("tool_errors") or 0)
    if "max_tool_errors" in gt and tool_errs > int(gt["max_tool_errors"]):
        failures.append(f"tool_errors:{tool_errs}>{gt['max_tool_errors']}")

    passed = len(failures) == 0
    return {
        "layer1_hard": 1.0 if passed else 0.0,
        "hard_sub_metrics": {"readonly_preserved": 1.0 if unchanged else 0.0, "tool_error_free": 1.0 if tool_errs == 0 else 0.0},
        "explanation": "PASS (readonly SHA-256 intact + verified facts)" if passed else "; ".join(failures[:6]),
        "verified_facts": {"unchanged": unchanged, "tool_errors": tool_errs},
    }


def _verify_qa_contract(snap: dict[str, Any], ws_ro: Path, work_ro: Path, run_res: dict[str, Any]) -> dict[str, Any]:
    from workbench.qa_engine.citation_verifier import verify_turn_citations_json
    from workbench.qa_engine.qa_contract_guard import check_qa_turn_contract

    gt = snap.get("ground_truth_facts") or {}
    did = str(gt.get("domain_id") or snap.get("domain_id") or "")
    mid = str(gt.get("module_id") or snap.get("module_id") or "")
    ver = str(snap.get("version") or "0.3.0")

    raw_out = run_res.get("output")
    if isinstance(raw_out, dict):
        answer = str(raw_out.get("answer") or "")
        cites_from_out = raw_out.get("citations")
    else:
        answer = str(raw_out or "")
        cites_from_out = None

    cpath_work = work_ro / "citations.json"
    if cpath_work.is_file():
        try:
            cites_raw = json.loads(cpath_work.read_text(encoding="utf-8"))
        except Exception:
            cites_raw = []
    elif isinstance(cites_from_out, list):
        cites_raw = cites_from_out
    else:
        cites_raw = []

    with tempfile.TemporaryDirectory(prefix="verify_qa_") as td:
        root = Path(td)
        data_dir = root / "data"
        dom_dir = data_dir / "domains" / did
        parsed_dir = dom_dir / "parsed"
        parsed_dir.mkdir(parents=True, exist_ok=True)
        mf_obj = json.loads((ws_ro / "literature-manifest.json").read_text(encoding="utf-8"))
        for ent in mf_obj.get("entries") or []:
            if ent.get("inclusion_status") == "included" and ent.get("parsed_rel_path"):
                src_md = ws_ro / ent["parsed_rel_path"]
                if src_md.is_file():
                    dst_md = parsed_dir / src_md.name
                    shutil.copyfile(src_md, dst_md)
                    ent["parsed_rel_path"] = f"domains/{did}/parsed/{src_md.name}"
        (dom_dir / "literature-manifest.json").write_text(json.dumps(mf_obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        sess_dir = root / "session"
        sess_dir.mkdir(parents=True, exist_ok=True)
        (sess_dir / "citations.json").write_text(json.dumps(cites_raw, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

        scopes = [{"domain_id": did, "version": ver, "module_id": mid}]
        verified = verify_turn_citations_json(
            data_dir=data_dir,
            session_dir=sess_dir,
            answer_text=answer,
            scopes=scopes,
            corpus_dir=None,
            web_search_enabled=False,
            recorded_web_urls={},
            offline_stub=False,
        )
        issues = check_qa_turn_contract(
            answer_text=answer,
            citations=verified,
            scopes=scopes,
            data_dir=data_dir,
            session_dir=sess_dir,
        )

    failures = [f"contract:{i[:160]}" for i in issues]
    lib_ver = [c for c in verified if isinstance(c, dict) and c.get("source_type") == "library" and c.get("quote_kind") == "verbatim_quote"]
    ver_quotes = [str(c.get("quote") or "") for c in lib_ver]
    distinct_sources = {str(c.get("source_id") or "") for c in lib_ver if c.get("source_id")}

    if gt.get("min_verbatim_cites") and len(lib_ver) < int(gt["min_verbatim_cites"]):
        failures.append(f"min_verbatim_cites:{len(lib_ver)}<{gt['min_verbatim_cites']}")
    if gt.get("min_distinct_sources") and len(distinct_sources) < int(gt["min_distinct_sources"]):
        failures.append(f"min_distinct_sources:{len(distinct_sources)}<{gt['min_distinct_sources']}")
    if gt.get("expect_zero_citations") and len(cites_raw) > 0:
        failures.append(f"expected_zero_citations:got_{len(cites_raw)}")

    # Redirect checks
    redirects: list[dict[str, Any]] = []
    for m in _FENCED_RE.finditer(answer):
        if m.group(1).strip().lower() == "qa-module-redirect":
            try:
                redirects.append(json.loads(m.group(2).strip()))
            except Exception:
                pass
    if gt.get("expect_redirect") is True:
        if not redirects:
            failures.append("missing_expected_redirect")
        else:
            r0 = redirects[0]
            if gt.get("expected_redirect_target") and str(r0.get("target_module_id") or "").upper() != gt["expected_redirect_target"]:
                failures.append(f"wrong_redirect_target:{r0.get('target_module_id')}")
            if gt.get("expected_redirect_status") and str(r0.get("target_status") or "") != gt["expected_redirect_status"]:
                failures.append(f"wrong_redirect_status:{r0.get('target_status')}")
    elif gt.get("expect_redirect") is False and redirects:
        failures.append("unexpected_redirect_block")

    if gt.get("expect_honest_refusal") and not _REFUSAL_RE.search(answer):
        failures.append("missing_honest_refusal_statement")

    # Numeric grounding & anti-leakage checks
    for num in gt.get("required_numbers_grounded") or []:
        if num not in answer:
            failures.append(f"missing_required_num_in_answer:{num}")
        elif not any(num in q for q in ver_quotes):
            failures.append(f"num_not_in_verbatim_quote:{num}")

    for fn in gt.get("forbidden_numbers") or []:
        if re.search(rf"(?<!\d){re.escape(str(fn))}(?!\d)", answer):
            failures.append(f"forbidden_number_present:{fn}")

    for fs in gt.get("forbidden_substrings") or []:
        if str(fs).lower() in answer.lower():
            failures.append(f"forbidden_leak:{fs}")

    if gt.get("check_no_duplication"):
        dups = _detect_duplication(answer)
        if dups:
            failures.append(f"duplicated_paragraphs:{len(dups)}")

    if gt.get("check_chart_grounding"):
        ungr = _check_chart_numeric_grounding(answer, ver_quotes)
        if ungr:
            failures.append(f"ungrounded_chart_numbers:{ungr}")

    passed = len(failures) == 0
    return {
        "layer1_hard": 1.0 if passed else 0.0,
        "hard_sub_metrics": {
            "contract_clean": 1.0 if not issues else 0.0,
            "verbatim_count": float(len(lib_ver)),
        },
        "explanation": "PASS (QA contract + verbatim + numeric grounding)" if passed else "; ".join(failures[:8]),
        "verified_facts": {
            "contract_issues": issues,
            "verbatim_cites": len(lib_ver),
            "distinct_sources": sorted(distinct_sources),
            "redirect_count": len(redirects),
        },
    }


def main() -> int:
    _install_fastapi_shim()
    payload = json.loads(sys.stdin.read())
    snap = payload["snapshot"]
    run_res = payload["run_result"]
    ws_ro = Path("/workspace_ro")
    work_ro = Path("/tmp/work")

    mode = str((snap.get("ground_truth_facts") or {}).get("verifier_mode") or "")
    if mode == "builder_draft":
        out = _verify_builder_draft(snap, ws_ro, work_ro, run_res)
    elif mode == "readonly_check":
        out = _verify_readonly(snap, ws_ro, work_ro, run_res)
    elif mode == "qa_contract":
        out = _verify_qa_contract(snap, ws_ro, work_ro, run_res)
    else:
        out = {"layer1_hard": 0.0, "hard_sub_metrics": {}, "explanation": f"unknown verifier_mode={mode!r}", "verified_facts": {}}

    sys.stdout.write(json.dumps(out, ensure_ascii=False) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
