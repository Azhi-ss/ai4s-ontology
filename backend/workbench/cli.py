"""CLI entry point for bootstrap-data, import-draft, export-html, verify-gate, and read-only query."""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
from pathlib import Path
from typing import Any

from workbench.actor import ActorContext
from workbench.config import get_settings
from workbench.corpus import annotate_all_published_releases, build_all_corpus_artifacts
from workbench.governance.bootstrap import bootstrap_data_repo
from workbench.governance.maturity_gaps import (
    count_actionable_gaps,
    extract_factual_gaps,
    resolve_term_stages,
)
from workbench.governance.release_service import collect_historical_codes
from workbench.governance.store import (
    domain_dir,
    get_sqlite_path,
    list_domains,
    load_domain_parsed_docs,
    read_domain_meta,
    read_draft_artifacts,
    read_literature_manifest,
    read_maturity,
    read_release_atlas_html,
    read_release_bundle,
    read_release_rules,
    read_stage_mapping,
)
from workbench.meta_schema.diff_engine import compute_patch
from workbench.meta_schema.html_compiler import compile_offline_atlas_html
from workbench.meta_schema.stage_gaps import read_gap_states_readonly
from workbench.meta_schema.structural_gate import evaluate_structural_gate
from workbench.plugin_host.bundle_importer import import_draft_from_path
from workbench.qa_engine.graph_explorer import (
    _iter_terms,
    _resolve_evidence_list,
    clean_source_note,
    find_relation_paths,
    is_placeholder_source,
    load_literature_samples as _load_literature_samples,
    resolve_term_code,
    search_tbox,
)
from workbench.qa_engine.literature_reader import (
    LiteratureAccessDeniedError,
    LiteratureNotFoundError,
    read_included_paper,
    search_included_literature,
)
from workbench.qa_engine.offline_bash import (
    enforce_scope_allowed,
    parse_allowed_scopes,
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
    return read_gap_states_readonly(get_sqlite_path(data_dir), domain_id)


def _clip_text(text: str, max_len: int, full: bool) -> str:
    s = (text or "").strip()
    if full or max_len <= 0 or len(s) <= max_len:
        return s
    return s[:max_len] + "…"


def _format_cli_json(payload: Any, full: bool) -> str:
    return json.dumps(
        payload,
        ensure_ascii=False,
        indent=2 if full else None,
    )


def _format_code_label(code: str, name_by_code: dict[str, str]) -> str:
    label = name_by_code.get(code)
    return f"{code}({label})" if label else code


def _handle_query_command(args: argparse.Namespace) -> int:
    data_dir: Path = args.data_dir
    action: str = args.query_action
    full: bool = bool(getattr(args, "full", False))
    raw_allowed_env = os.environ.get("WORKBENCH_ALLOWED_SCOPES")
    scope_enforced = raw_allowed_env is not None
    allowed_scopes = parse_allowed_scopes(raw_allowed_env)

    if action == "domains":
        rows: list[dict[str, Any]] = []
        if scope_enforced:
            for did, ver in allowed_scopes:
                dom_meta = read_domain_meta(data_dir, did)
                bundle = read_release_bundle(data_dir, did, ver or None)
                maturity = read_maturity(data_dir, did)
                rows.append(
                    {
                        "id": did,
                        "display_name": dom_meta.get("display_name") or bundle.domain_name or did,
                        "version": bundle.version,
                        "head_version": dom_meta.get("head_version") or bundle.version,
                        "counts": {
                            "entity_types": len(bundle.entity_types),
                            "relation_types": len(bundle.relation_types),
                            "properties": len(bundle.properties),
                            "parameter_catalog": len(bundle.parameter_catalog),
                            "sources": len(bundle.sources),
                        },
                        "maturity": {
                            st: {"level": cell.level, "source_kind": cell.source_kind}
                            for st, cell in maturity.items()
                        },
                    }
                )
            print(
                _format_cli_json(
                    {
                        "domains": rows,
                        "scope_locked": True,
                        "allowed_scopes": [
                            {"domain_id": d, "version": v} for d, v in allowed_scopes
                        ],
                    },
                    full,
                )
            )
            return 0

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
        print(_format_cli_json({"domains": rows}, full))
        return 0

    if action == "papers":
        sqlite_path_p = get_sqlite_path(data_dir)
        req_domain = (getattr(args, "domain", None) or "").strip()
        req_version = getattr(args, "version", None)
        target_scopes: list[tuple[str, str | None]] = []
        try:
            if req_domain:
                eff_v = enforce_scope_allowed(req_domain, req_version)
                target_scopes = [(req_domain, eff_v)]
            elif scope_enforced:
                if not allowed_scopes:
                    raise PermissionError(
                        "越权查询被拒绝：当前会话未授权任何本体图谱范围（fail-closed）。"
                    )
                target_scopes = [(d, v or None) for d, v in allowed_scopes]
            else:
                target_scopes = [(str(dom["id"]), None) for dom in list_domains(data_dir)]
            payload_papers = search_included_literature(
                data_dir=data_dir,
                scopes=target_scopes,
                query=getattr(args, "q", None),
                source_id=getattr(args, "source_id", None),
                doi=getattr(args, "doi", None),
                concept=getattr(args, "term", None),
                limit=getattr(args, "limit", 12),
                full=full,
                sqlite_path=sqlite_path_p if sqlite_path_p.exists() else None,
            )
        except (PermissionError, LiteratureAccessDeniedError, LiteratureNotFoundError, ValueError) as exc:
            print(
                _format_cli_json(
                    {
                        "error": str(exc),
                        "domain_id": req_domain or None,
                        "allowed_scopes": [
                            {"domain_id": d, "version": v} for d, v in allowed_scopes
                        ],
                    },
                    full,
                ),
                file=sys.stderr,
            )
            return 1
        print(_format_cli_json(payload_papers, full))
        return 0

    if action == "paper":
        paper_domain = str(args.domain).strip()
        try:
            eff_v_paper = enforce_scope_allowed(paper_domain, args.version)
            payload_paper = read_included_paper(
                data_dir=data_dir,
                domain_id=paper_domain,
                source_id=args.source_id,
                version=eff_v_paper,
                toc_only=bool(getattr(args, "toc", False)),
                section=getattr(args, "section", None),
                location=getattr(args, "location", None),
                paragraphs=getattr(args, "paragraphs", None),
                page=getattr(args, "page", None),
                quote=getattr(args, "quote", None),
                window=int(getattr(args, "window", 1)),
                full=full,
            )
        except (PermissionError, LiteratureAccessDeniedError, LiteratureNotFoundError, ValueError) as exc:
            print(
                _format_cli_json(
                    {
                        "error": str(exc),
                        "domain_id": paper_domain,
                        "source_id": args.source_id,
                        "allowed_scopes": [
                            {"domain_id": d, "version": v} for d, v in allowed_scopes
                        ],
                    },
                    full,
                ),
                file=sys.stderr,
            )
            return 1
        print(_format_cli_json(payload_paper, full))
        return 0

    domain_id: str = args.domain
    try:
        effective_version = enforce_scope_allowed(domain_id, args.version)
    except PermissionError as exc:
        print(
            _format_cli_json(
                {
                    "error": str(exc),
                    "domain_id": domain_id,
                    "version": args.version,
                    "allowed_scopes": [
                        {"domain_id": d, "version": v} for d, v in allowed_scopes
                    ],
                },
                full,
            ),
            file=sys.stderr,
        )
        return 1

    dom_path = domain_dir(data_dir, domain_id)
    bundle = read_release_bundle(data_dir, domain_id, effective_version)
    sqlite_path = get_sqlite_path(data_dir)
    placeholder_ids = {s.id for s in bundle.sources if is_placeholder_source(s)}

    if action == "samples":
        q_kw = (getattr(args, "q", None) or "").strip().lower()
        all_samples = _load_literature_samples(dom_path)
        matched_samples: list[dict[str, Any]] = []
        for smp in all_samples:
            if q_kw:
                hay = " ".join(
                    [
                        smp["doi"],
                        smp["location"],
                        smp["quote"],
                        json.dumps(smp["triples"], ensure_ascii=False),
                        " ".join(str(p) for p in smp["parameters"]),
                    ]
                ).lower()
                if q_kw not in hay:
                    continue
            matched_samples.append(
                smp
                if full
                else {
                    **smp,
                    "quote": _clip_text(smp["quote"], 180, False),
                }
            )
        print(
            _format_cli_json(
                {
                    "domain_id": bundle.domain_id,
                    "version": bundle.version,
                    "note": "文献样例，不是本体断言",
                    "total": len(matched_samples),
                    "samples": matched_samples,
                },
                full,
            )
        )
        return 0

    if action == "search":
        hits = search_tbox(
            sqlite_path if sqlite_path.exists() else None,
            bundle,
            args.q,
            limit=args.limit,
        )
        compact_hits: list[dict[str, Any]] = []
        for h in hits:
            evs = h.get("evidence") or []
            if full:
                compact_evs = evs
            else:
                compact_evs = [
                    {
                        k: v
                        for k, v in {
                            "source_id": ev.get("source_id") or "",
                            "doi": ev.get("doi"),
                            "location": ev.get("location") or "",
                            "quote": (
                                str(ev.get("quote") or "")
                                if (ev.get("quote_kind") or "verbatim_quote") == "verbatim_quote"
                                else _clip_text(str(ev.get("quote") or ""), 140, False)
                            ),
                            "quote_kind": (
                                ev.get("quote_kind") or "verbatim_quote"
                                if ev.get("quote")
                                else ""
                            ),
                        }.items()
                        if v
                    }
                    for ev in evs[:1]
                ]
            row: dict[str, Any] = {
                "code": h["code"],
                "name": h["name"],
                "kind": h["kind"],
                "definition": _clip_text(str(h.get("definition") or ""), 110, full),
            }
            if h.get("module"):
                row["module"] = h["module"]
            if h.get("units"):
                row["units"] = h["units"]
            if h.get("datatype"):
                row["datatype"] = h["datatype"]
            if h.get("source_note"):
                row["source_note"] = _clip_text(str(h["source_note"]), 80, full)
            if compact_evs:
                row["evidence"] = compact_evs
            compact_hits.append(row)
        print(
            _format_cli_json(
                {
                    "domain_id": bundle.domain_id,
                    "version": bundle.version,
                    "query": args.q,
                    "total": len(compact_hits),
                    "hits": compact_hits,
                },
                full,
            )
        )
        return 0

    if action == "detail":
        code = resolve_term_code(
            bundle, args.term, sqlite_path if sqlite_path.exists() else None
        )
        if not code:
            print(
                _format_cli_json(
                    {
                        "found": False,
                        "domain_id": bundle.domain_id,
                        "version": bundle.version,
                        "query": args.term,
                    },
                    full,
                )
            )
            return 1
        spec = read_stage_mapping(data_dir, domain_id)
        stage_map = resolve_term_stages(bundle, spec).get("term_stages") or {}
        source_doi_by_id = {s.id: s.doi for s in bundle.sources if s.doi}
        active_by_code = {
            t.code: (k, t) for k, t in _iter_terms(bundle, include_deprecated=False)
        }
        name_by_code = {c: t.name for c, (_, t) in active_by_code.items()}
        kind, term = active_by_code[code]

        # Walk class inheritance hierarchy for entities so inherited relations/properties surface directly
        ancestors: list[dict[str, str]] = []
        subclasses: list[dict[str, str]] = []
        anc_order: list[str] = [code]
        seen_anc: set[str] = {code}
        if kind == "entity":
            curr = getattr(term, "parent", None)
            while curr and curr in active_by_code and curr not in seen_anc:
                seen_anc.add(curr)
                anc_order.append(curr)
                ancestors.append({"code": curr, "name": name_by_code[curr]})
                curr = getattr(active_by_code[curr][1], "parent", None)
            subclasses = [
                {"code": e.code, "name": e.name}
                for e in bundle.entity_types
                if e.lifecycle_status != "deprecated" and e.parent == code
            ]

        anc_rank = {c: idx for idx, c in enumerate(anc_order)}

        def _best_match(candidates: list[str]) -> tuple[int, str | None]:
            matched = [c for c in candidates if c in anc_rank]
            if not matched:
                return (999, None)
            best = min(matched, key=lambda c: anc_rank[c])
            return (anc_rank[best], best)

        rel_candidates: list[tuple[int, int, dict[str, Any]]] = []
        for r in bundle.relation_types:
            if r.lifecycle_status == "deprecated":
                continue
            r_src, via_src = _best_match(r.source)
            r_tgt, via_tgt = _best_match(r.target)
            best_rank = min(r_src, r_tgt)
            if best_rank >= 999:
                continue
            via_code = via_src if r_src <= r_tgt else via_tgt
            role = "source" if r_src <= r_tgt else "target"
            real_rel_evs = [
                ev
                for ev in _resolve_evidence_list(r, source_doi_by_id)
                if ev.get("source_id") not in placeholder_ids
            ]
            is_schema_constraint = not real_rel_evs or best_rank > 0
            rel_item: dict[str, Any] = {
                "code": r.code,
                "name": r.name,
                "source": [_format_code_label(c, name_by_code) for c in r.source],
                "target": [_format_code_label(c, name_by_code) for c in r.target],
            }
            if is_schema_constraint:
                rel_item["note"] = "本体约束，不是事实"
            if via_code and via_code != code:
                rel_item["via"] = _format_code_label(via_code, name_by_code)
            if real_rel_evs:
                ev0 = real_rel_evs[0]
                ref = f"{ev0['source_id']}/{ev0['doi']}" if ev0.get("doi") else ev0.get("source_id")
                if ref:
                    rel_item["ref"] = ref
            if full:
                rel_item["role"] = role
            rel_candidates.append((0 if best_rank == 0 else 1, best_rank, rel_item))

        rel_candidates.sort(key=lambda item: (item[0], item[1], item[2]["code"]))
        rel_limit = None if full else 14
        connected_rels = [item[2] for item in rel_candidates[:rel_limit]]

        prop_candidates: list[tuple[int, dict[str, Any]]] = []
        for p in bundle.properties:
            if p.lifecycle_status == "deprecated":
                continue
            rank, via_code = _best_match(p.owners)
            if rank < 999:
                prop_item: dict[str, Any] = {
                    "code": p.code,
                    "name": p.name,
                    "kind": "attribute",
                }
                if full:
                    prop_item["datatype"] = p.datatype
                if via_code and via_code != code and full:
                    prop_item["via"] = _format_code_label(via_code, name_by_code)
                prop_candidates.append((rank, prop_item))
        for p in bundle.parameter_catalog:
            if p.lifecycle_status == "deprecated":
                continue
            rank, via_code = _best_match(p.owners)
            if rank < 999:
                param_item: dict[str, Any] = {
                    "code": p.code,
                    "name": p.name,
                    "kind": "parameter",
                    "units": p.units,
                }
                if via_code and via_code != code and full:
                    param_item["via"] = _format_code_label(via_code, name_by_code)
                prop_candidates.append((rank, param_item))
        prop_candidates.sort(key=lambda item: (item[0], item[1]["kind"], item[1]["code"]))
        prop_limit = None if full else 10
        attached_props = [item[1] for item in prop_candidates[:prop_limit]]

        # Surface active sibling terms / parameters whose name or definition mentions this term
        related_terms: list[dict[str, Any]] = []
        if len(term.name) >= 2:
            needle = term.name.lower()
            for r_kind, r_term in _iter_terms(bundle, include_deprecated=False):
                if r_term.code == code:
                    continue
                if needle in r_term.name.lower() or needle in r_term.definition.lower():
                    r_evs = [
                        ev
                        for ev in _resolve_evidence_list(r_term, source_doi_by_id)
                        if ev.get("source_id") not in placeholder_ids
                    ]
                    r_ref = ""
                    if r_evs:
                        r_ev0 = r_evs[0]
                        r_ref = (
                            f"{r_ev0['source_id']}/{r_ev0['doi']}"
                            if r_ev0.get("doi")
                            else str(r_ev0.get("source_id") or "")
                        )
                    entry_rel: dict[str, Any] = {
                        "code": r_term.code,
                        "name": r_term.name,
                        "kind": r_kind,
                        "definition": _clip_text(r_term.definition, 70, full),
                    }
                    if r_ref:
                        entry_rel["ref"] = r_ref
                    related_terms.append(entry_rel)
                    if not full and len(related_terms) >= 8:
                        break

        evs_resolved = [
            ev
            for ev in _resolve_evidence_list(term, source_doi_by_id)
            if ev.get("source_id") not in placeholder_ids
        ]
        if not full:
            evs_resolved = [
                {
                    **ev,
                    "quote": (
                        str(ev.get("quote") or "")
                        if (ev.get("quote_kind") or "verbatim_quote") == "verbatim_quote"
                        else _clip_text(str(ev.get("quote") or ""), 220, False)
                    ),
                }
                for ev in evs_resolved[:3]
            ]

        matching_samples: list[dict[str, Any]] = []
        for smp in _load_literature_samples(dom_path):
            tri_hit = any(
                term.name in str(cell) or term.code == str(cell)
                for tri in smp["triples"]
                if isinstance(tri, list)
                for cell in tri
            )
            param_hit = any(
                term.code == str(p) or term.name == str(p) for p in smp["parameters"]
            )
            quote_hit = len(term.name) >= 2 and term.name.lower() in smp["quote"].lower()
            if tri_hit or param_hit or quote_hit:
                matching_samples.append(
                    smp
                    if full
                    else {
                        "note": smp["note"],
                        "doi": smp["doi"],
                        "location": smp["location"],
                        "triples": smp["triples"],
                        "quote": _clip_text(smp["quote"], 160, False),
                    }
                )

        detail_payload: dict[str, Any] = {
            "found": True,
            "domain_id": bundle.domain_id,
            "version": bundle.version,
            "code": term.code,
            "name": term.name,
            "kind": kind,
            "layer": "类型层（TBox 模式定义）",
            "instance_status": "当前本体包仅收录类型层（TBox）定义，无实例层（ABox）个体记录",
            "module": term.module,
            "stages": stage_map.get(term.code, []),
            "definition": _clip_text(term.definition, 240, full),
            "source_note": clean_source_note(term.source_note, placeholder_ids),
            "evidence": evs_resolved,
            "ancestors": ancestors,
            "connected_relations": connected_rels,
            "attached_properties": attached_props,
        }
        if matching_samples:
            detail_payload["literature_samples"] = matching_samples
        if full:
            detail_payload["why_needed"] = term.why_needed
            detail_payload["audit_status"] = term.audit_status
            detail_payload["adoption_status"] = term.adoption_status
        else:
            detail_payload["adoption_status"] = term.adoption_status or term.audit_status
        if subclasses:
            detail_payload["subclasses"] = subclasses if full else subclasses[:12]
        if related_terms:
            detail_payload["related_terms"] = related_terms
        print(_format_cli_json(detail_payload, full))
        return 0

    if action == "paths":
        spec = read_stage_mapping(data_dir, domain_id)
        stage_map = resolve_term_stages(bundle, spec).get("term_stages") or {}
        sx = sqlite_path if sqlite_path.exists() else None
        start_code = resolve_term_code(bundle, args.start, sx)
        if not start_code:
            print(
                _format_cli_json(
                    {
                        "domain_id": bundle.domain_id,
                        "version": bundle.version,
                        "paths": [],
                        "error": f"Start concept not found: {args.start}",
                    },
                    full,
                )
            )
            return 1
        target_code = resolve_term_code(bundle, args.target, sx) if args.target else None
        if args.target and not target_code:
            print(
                _format_cli_json(
                    {
                        "domain_id": bundle.domain_id,
                        "version": bundle.version,
                        "start_code": start_code,
                        "paths": [],
                        "error": f"Target concept not found: {args.target}",
                    },
                    full,
                )
            )
            return 0

        active_terms = {t.code: t for _, t in _iter_terms(bundle, include_deprecated=False)}
        name_by_code = {c: t.name for c, t in active_terms.items()}
        code_by_name = {t.name: c for c, t in active_terms.items()}
        start_term = active_terms[start_code]
        target_term = active_terms.get(target_code) if target_code else None

        include_schema = bool(getattr(args, "include_schema", False))
        recorded_paths = find_relation_paths(
            bundle=bundle,
            start_code=start_code,
            target_code=target_code,
            target_stage_or_kind=args.stage,
            max_hops=args.max_hops,
            max_results=8,
            stage_assignments=stage_map,
            include_schema_constraints=False,
        )

        # Include paper extraction triples matching start (and target if specified) as literature_sample paths
        sample_paths: list[dict[str, Any]] = []
        for smp in _load_literature_samples(dom_path):
            for tri in smp["triples"]:
                if not isinstance(tri, list) or len(tri) != 3:
                    continue
                subj, pred, obj = str(tri[0]).strip(), str(tri[1]).strip(), str(tri[2]).strip()
                touches_start = subj == start_term.name or obj == start_term.name
                if not touches_start:
                    continue
                if target_term is not None and not (
                    subj == target_term.name or obj == target_term.name
                ):
                    continue
                subj_code = code_by_name.get(subj) or subj
                obj_code = code_by_name.get(obj) or obj
                sample_paths.append(
                    {
                        "hops": 1,
                        "layer": "literature_sample",
                        "note": "文献样例，不是本体断言",
                        "doi": smp["doi"],
                        "location": smp["location"],
                        "summary": f"{subj} --[{pred}]--> {obj}",
                        "nodes": [
                            {"code": subj_code, "name": subj},
                            {"code": obj_code, "name": obj},
                        ],
                        "edges": [f"{subj}({subj_code}) -[{pred}]-> {obj}({obj_code})"],
                    }
                )

        def _compact_path(p: dict[str, Any]) -> dict[str, Any]:
            if full:
                return p
            out_p: dict[str, Any] = {
                "hops": p["hops"],
                "layer": p.get("layer", "recorded"),
                "summary": p["summary"],
                "nodes": [{"code": n["code"], "name": n["name"]} for n in p.get("nodes", [])],
                "edges": [
                    f"{e['from_name']}({e['from_code']}) -[{e['relation_name']}({e['relation_code']})]-> {e['to_name']}({e['to_code']})"
                    for e in p.get("edges", [])
                ],
            }
            if p.get("note"):
                out_p["note"] = p["note"]
            return out_p

        out_paths = [_compact_path(p) for p in recorded_paths] + sample_paths
        payload_paths: dict[str, Any] = {
            "domain_id": bundle.domain_id,
            "version": bundle.version,
            "start_code": start_code,
            "target_code": target_code,
            "paths": out_paths,
        }

        if target_code or args.stage:
            all_schema = find_relation_paths(
                bundle=bundle,
                start_code=start_code,
                target_code=target_code,
                target_stage_or_kind=args.stage,
                max_hops=args.max_hops,
                max_results=8,
                stage_assignments=stage_map,
                include_schema_constraints=True,
            )
            recorded_sigs = {p["summary"] for p in recorded_paths}
            schema_only = [
                _compact_path(p)
                for p in all_schema
                if p["summary"] not in recorded_sigs
            ]
            if include_schema:
                payload_paths["paths"] = out_paths + schema_only
            elif schema_only:
                payload_paths["schema_constraint_paths"] = schema_only
        else:
            # Build inheritance-aware schema-layer allowed relation summary separately (never with S0 evidence)
            anc_codes: set[str] = {start_code}
            curr_c: str | None = getattr(start_term, "parent", None)
            while curr_c and curr_c in active_terms and curr_c not in anc_codes:
                anc_codes.add(curr_c)
                curr_c = getattr(active_terms[curr_c], "parent", None)
            allowed_schema_rels: list[dict[str, Any]] = []
            for r in bundle.relation_types:
                if r.lifecycle_status == "deprecated":
                    continue
                if any(c in anc_codes for c in r.source) or any(
                    c in anc_codes for c in r.target
                ):
                    allowed_schema_rels.append(
                        {
                            "code": r.code,
                            "name": r.name,
                            "note": "本体约束，不是事实",
                            "source": [_format_code_label(c, name_by_code) for c in r.source],
                            "target": [_format_code_label(c, name_by_code) for c in r.target],
                        }
                    )
            if allowed_schema_rels:
                payload_paths["allowed_schema_relations"] = (
                    allowed_schema_rels if full else allowed_schema_rels[:12]
                )
        print(_format_cli_json(payload_paths, full))
        return 0

    if action == "gaps":
        spec = read_stage_mapping(data_dir, domain_id)
        gap_states = _read_gap_states_readonly(data_dir, domain_id)
        all_gaps = extract_factual_gaps(domain_dir(data_dir, domain_id), bundle, spec, gap_states)
        maturity = read_maturity(data_dir, domain_id)
        filtered = [g for g in all_gaps if not args.stage or g.stage == args.stage]
        counts_by_type: dict[str, int] = {}
        for g in filtered:
            counts_by_type[g.gap_type] = counts_by_type.get(g.gap_type, 0) + 1
        gap_limit = None if full else 15
        out_gaps = [
            g.model_dump(mode="json")
            if full
            else {
                k: v
                for k, v in {
                    "gap_id": g.gap_id,
                    "gap_type": g.gap_type,
                    "stage": g.stage,
                    "target_code": g.target_code,
                    "summary": g.summary,
                    "confirmation_state": g.confirmation_state,
                }.items()
                if v is not None
            }
            for g in filtered[:gap_limit]
        ]
        print(
            _format_cli_json(
                {
                    "domain_id": bundle.domain_id,
                    "version": bundle.version,
                    "maturity": {
                        st: cell.model_dump(mode="json")
                        if full
                        else {"level": cell.level, "source_kind": cell.source_kind}
                        for st, cell in maturity.items()
                        if not args.stage or st == args.stage
                    },
                    "total_gaps": len(filtered),
                    "actionable_count": count_actionable_gaps(filtered),
                    "counts_by_type": counts_by_type,
                    "gaps": out_gaps,
                },
                full,
            )
        )
        return 0

    if action == "rules":
        rules_text = read_release_rules(data_dir, domain_id, bundle.version)
        if not full and len(rules_text) > 3500:
            print(
                rules_text[:3500]
                + f"\n...[已截断至 3500 字符（共 {len(rules_text)} 字符）；需要全文请追加 --full]..."
            )
        else:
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
