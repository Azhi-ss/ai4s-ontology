"""Term neighborhood inspection with inheritance, bridged schema relations, and evidence aggregation."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from workbench.meta_schema.models import BaseOntologyTerm, OntologyBundle, TermKind
from workbench.meta_schema.stage_gaps import build_entity_ancestor_chains
from workbench.qa_engine.graph_explorer import (
    _iter_terms,
    _resolve_evidence_list,
    _shared_cjk_or_ascii_overlap,
    clean_source_note,
    is_placeholder_source,
    load_literature_samples,
    resolve_term_code,
)
from workbench.qa_engine.graph_loader import (
    clip_text,
    format_code_label,
    format_ref_short,
)


def inspect_single_term_in_bundle(
    *,
    bundle: OntologyBundle,
    dom_dir: Path,
    stage_map: dict[str, list[str]],
    raw_term_query: str,
    full: bool,
    include_modeling: bool = False,
    sqlite_path: Path | None = None,
) -> dict[str, Any] | None:
    """Resolve `raw_term_query` in `bundle` and build its full inheritance/relation/evidence neighborhood."""
    code = resolve_term_code(bundle, raw_term_query, sqlite_path)
    if not code:
        return None

    placeholder_ids = {s.id for s in bundle.sources if is_placeholder_source(s)}
    source_doi_by_id = {s.id: s.doi for s in bundle.sources if s.doi}
    source_title_by_id = {s.id: s.name for s in bundle.sources if s.name}
    active_by_code: dict[str, tuple[TermKind, BaseOntologyTerm]] = {
        t.code: (k, t) for k, t in _iter_terms(bundle, include_deprecated=False)
    }
    if code not in active_by_code:
        return None
    name_by_code = {c: t.name for c, (_, t) in active_by_code.items()}
    kind, term = active_by_code[code]

    anc_chains = build_entity_ancestor_chains(bundle)
    anc_order: list[str] = (
        [c for c in anc_chains.get(code, [code]) if c in active_by_code]
        if kind == "entity"
        else [code]
    )
    seen_anc = set(anc_order)
    ancestors = [{"code": c, "name": name_by_code[c]} for c in anc_order[1:]]
    subclasses: list[dict[str, str]] = []
    siblings: list[dict[str, Any]] = []
    parent_code = getattr(term, "parent", None) if kind == "entity" else None

    if kind == "entity":
        for ent in bundle.entity_types:
            if ent.lifecycle_status == "deprecated":
                continue
            if ent.parent == code:
                subclasses.append({"code": ent.code, "name": ent.name})
            elif parent_code and ent.parent == parent_code and ent.code != code:
                sib_evs = [
                    ev
                    for ev in _resolve_evidence_list(ent, source_doi_by_id)
                    if ev.get("source_id") not in placeholder_ids
                ]
                sib_ref = format_ref_short(
                    sib_evs, clean_source_note(ent.source_note, placeholder_ids)
                )
                sib_entry: dict[str, Any] = {"code": ent.code, "name": ent.name}
                if sib_ref:
                    sib_entry["ref"] = sib_ref
                siblings.append(sib_entry)

    anc_rank = {c: idx for idx, c in enumerate(anc_order)}

    def _best_anc(candidates: list[str]) -> tuple[int, str | None]:
        matched = [c for c in candidates if c in anc_rank]
        if not matched:
            return (999, None)
        best = min(matched, key=lambda c: anc_rank[c])
        return (anc_rank[best], best)

    asserted_rels: list[dict[str, Any]] = []
    schema_rels: list[dict[str, Any]] = []
    direct_connected_classes: set[str] = set()

    for r in bundle.relation_types:
        if r.lifecycle_status == "deprecated":
            continue
        r_src, via_src = _best_anc(r.source)
        r_tgt, via_tgt = _best_anc(r.target)
        best_rank = min(r_src, r_tgt)
        if best_rank >= 999:
            continue
        via_code = via_src if r_src <= r_tgt else via_tgt
        role = "source" if r_src <= r_tgt else "target"
        if best_rank <= 1:
            for other_c in (r.target if role == "source" else r.source):
                if other_c not in seen_anc:
                    direct_connected_classes.add(other_c)

        real_rel_evs = [
            ev
            for ev in _resolve_evidence_list(r, source_doi_by_id)
            if ev.get("source_id") not in placeholder_ids
        ]
        rel_obj: dict[str, Any] = {
            "code": r.code,
            "name": r.name,
            "role": role,
            "source": [format_code_label(c, name_by_code) for c in r.source],
            "target": [format_code_label(c, name_by_code) for c in r.target],
        }
        if r.definition:
            rel_obj["definition"] = clip_text(r.definition, 120, full)
        if via_code and via_code != code:
            rel_obj["via"] = format_code_label(via_code, name_by_code)
        if real_rel_evs:
            rel_obj["ref"] = format_ref_short(real_rel_evs, "")

        if best_rank == 0 and real_rel_evs:
            asserted_rels.append(rel_obj)
        else:
            rel_obj["note"] = "本体约束，不是事实"
            schema_rels.append(rel_obj)

    bridged_rels: list[dict[str, Any]] = []
    if include_modeling and kind == "entity" and direct_connected_classes:
        already_codes = {r["code"] for r in asserted_rels} | {
            r["code"] for r in schema_rels
        }
        for bridge_cls in sorted(direct_connected_classes):
            if bridge_cls not in active_by_code:
                continue
            bridge_kind, bridge_term = active_by_code[bridge_cls]
            if bridge_kind != "entity":
                continue
            for r in bundle.relation_types:
                if r.lifecycle_status == "deprecated" or r.code in already_codes:
                    continue
                if bridge_cls in r.source or bridge_cls in r.target:
                    bridged_rels.append(
                        {
                            "bridge_class": format_code_label(bridge_cls, name_by_code),
                            "bridge_definition": clip_text(bridge_term.definition, 100, full),
                            "relation_code": r.code,
                            "relation_name": r.name,
                            "relation_definition": clip_text(r.definition, 100, full),
                            "source": [format_code_label(c, name_by_code) for c in r.source],
                            "target": [format_code_label(c, name_by_code) for c in r.target],
                            "note": "关联类的模式层关系签名（本体约束，不是当前词项已断言事实）",
                        }
                    )
                    if not full and len(bridged_rels) >= 10:
                        break
            if not full and len(bridged_rels) >= 10:
                break

    attached_props: list[dict[str, Any]] = []
    for p in bundle.properties:
        if p.lifecycle_status == "deprecated":
            continue
        rank, via_code = _best_anc(p.owners)
        if rank < 999:
            p_item: dict[str, Any] = {
                "code": p.code,
                "name": p.name,
                "kind": "attribute",
                "datatype": p.datatype,
            }
            if via_code and via_code != code:
                p_item["via"] = format_code_label(via_code, name_by_code)
            attached_props.append(p_item)

    for p in bundle.parameter_catalog:
        if p.lifecycle_status == "deprecated":
            continue
        rank, via_code = _best_anc(p.owners)
        if rank < 999:
            pm_item: dict[str, Any] = {
                "code": p.code,
                "name": p.name,
                "kind": "parameter",
                "units": p.units,
            }
            if via_code and via_code != code:
                pm_item["via"] = format_code_label(via_code, name_by_code)
            attached_props.append(pm_item)

    evs_resolved: list[dict[str, Any]] = []
    my_source_ids: set[str] = set()
    my_dois: set[str] = set()
    for ev in _resolve_evidence_list(term, source_doi_by_id):
        sid_ev = str(ev.get("source_id") or "")
        if sid_ev in placeholder_ids:
            continue
        if sid_ev:
            my_source_ids.add(sid_ev)
        if ev.get("doi"):
            my_dois.add(str(ev["doi"]))
        ev_kind = ev.get("quote_kind") or "verbatim_quote"
        ev_entry: dict[str, Any] = {
            "source_id": sid_ev,
            "doi": ev.get("doi"),
            "location": ev.get("location") or "",
            "quote": (
                str(ev.get("quote") or "")
                if ev_kind == "verbatim_quote"
                else clip_text(str(ev.get("quote") or ""), 280, full)
            ),
            "quote_kind": ev_kind,
        }
        if ev.get("modeling_reason"):
            ev_entry["modeling_reason"] = clip_text(str(ev["modeling_reason"]), 180, full)
        stitle = source_title_by_id.get(sid_ev)
        if stitle:
            ev_entry["source_name"] = stitle
        evs_resolved.append(ev_entry)

    needle = term.name.lower() if len(term.name) >= 2 else ""
    matching_samples: list[dict[str, Any]] = []
    sample_mentioned_names: set[str] = set()
    for smp in load_literature_samples(dom_dir):
        tri_hit = False
        for tri in smp["triples"]:
            if not isinstance(tri, list):
                continue
            if any(term.name in str(cell) or term.code == str(cell) for cell in tri):
                tri_hit = True
                for cell in tri:
                    cs = str(cell).strip()
                    if cs and cs != term.name and cs != term.code:
                        sample_mentioned_names.add(cs.lower())
        param_hit = any(
            term.code == str(p) or term.name == str(p) for p in smp["parameters"]
        )
        quote_hit = bool(needle and needle in smp["quote"].lower())
        if tri_hit or param_hit or quote_hit:
            matching_samples.append(smp)

    neighbor_rows: list[tuple[int, dict[str, Any]]] = []
    attached_codes = {p["code"] for p in attached_props}
    for r_kind, r_term in _iter_terms(bundle, include_deprecated=False):
        if r_term.code == code or r_term.code in attached_codes:
            continue
        r_evs = [
            ev
            for ev in _resolve_evidence_list(r_term, source_doi_by_id)
            if ev.get("source_id") not in placeholder_ids
        ]
        r_sids = {str(e.get("source_id")) for e in r_evs if e.get("source_id")}
        r_dois = {str(e.get("doi")) for e in r_evs if e.get("doi")}
        shared_src = bool((my_source_ids & r_sids) or (my_dois & r_dois))
        sample_linked = (
            r_term.name.lower() in sample_mentioned_names
            or r_term.code.lower() in sample_mentioned_names
        )
        name_or_def_hit = bool(
            needle
            and (
                needle in r_term.name.lower()
                or needle in r_term.definition.lower()
                or any(needle in str(e.get("quote") or "").lower() for e in r_evs)
            )
        )
        overlap_hit = _shared_cjk_or_ascii_overlap(term.name, r_term.name)

        if not (
            sample_linked
            or name_or_def_hit
            or (shared_src and overlap_hit)
            or (r_kind == "parameter" and overlap_hit)
        ):
            continue

        prio = 0 if (sample_linked or name_or_def_hit) else (1 if shared_src else 2)
        r_clean_note = clean_source_note(r_term.source_note, placeholder_ids)
        n_obj: dict[str, Any] = {
            "code": r_term.code,
            "name": r_term.name,
            "kind": r_kind,
            "definition": clip_text(r_term.definition, 140, full),
        }
        if r_kind == "parameter":
            n_obj["units"] = list(getattr(r_term, "units", []) or [])
        elif r_kind == "attribute":
            n_obj["datatype"] = getattr(r_term, "datatype", "")
        if include_modeling and r_kind in ("parameter", "attribute"):
            r_owners = getattr(r_term, "owners", []) or []
            n_obj["owners"] = [format_code_label(c, name_by_code) for c in r_owners]
        if r_evs:
            ev0 = r_evs[0]
            n_obj["ref"] = format_ref_short(r_evs, r_clean_note)
            if ev0.get("location"):
                n_obj["location"] = ev0["location"]
            if ev0.get("quote"):
                ev0_kind = ev0.get("quote_kind") or "verbatim_quote"
                n_obj["quote"] = (
                    str(ev0["quote"])
                    if ev0_kind == "verbatim_quote"
                    else clip_text(str(ev0["quote"]), 200, full)
                )
                n_obj["quote_kind"] = ev0_kind
        elif r_clean_note:
            n_obj["ref"] = r_clean_note
        neighbor_rows.append((prio, n_obj))

    neighbor_rows.sort(key=lambda pair: (pair[0], pair[1]["kind"], pair[1]["code"]))
    neighbor_limit = 25 if full else 12
    neighbors = [pair[1] for pair in neighbor_rows[:neighbor_limit]]

    clean_note_str = clean_source_note(term.source_note, placeholder_ids)
    result: dict[str, Any] = {
        "found": True,
        "domain_id": bundle.domain_id,
        "version": bundle.version,
        "code": term.code,
        "name": term.name,
        "kind": kind,
        "category": term.module or bundle.domain_name or bundle.domain_id,
        "definition": clip_text(term.definition, 320, full),
        "evidence": evs_resolved if full else evs_resolved[:4],
    }
    if clean_note_str:
        result["domain_note"] = clean_note_str
    if asserted_rels:
        result["relations"] = asserted_rels
    if attached_props:
        result["properties"] = attached_props if full else attached_props[:14]
    if kind == "entity":
        result["ancestors"] = ancestors
        if subclasses:
            result["subclasses"] = subclasses if full else subclasses[:14]
        if siblings:
            result["siblings"] = siblings if full else siblings[:10]
    elif kind == "relation":
        result["source_endpoints"] = [
            format_code_label(c, name_by_code) for c in getattr(term, "source", [])
        ]
        result["target_endpoints"] = [
            format_code_label(c, name_by_code) for c in getattr(term, "target", [])
        ]
    elif kind == "parameter":
        result["units"] = list(getattr(term, "units", []) or [])
    elif kind == "attribute":
        result["datatype"] = getattr(term, "datatype", "")

    if neighbors:
        result["related_domain_items"] = neighbors
    if matching_samples:
        result["literature_extractions"] = [
            {
                "source_kind": "literature_extraction_sample",
                "provenance_note": "文献抽取样例（非发布版正式连边）",
                "doi": s["doi"],
                "location": s["location"],
                "triples": s["triples"],
                "quote": s["quote"] if full else clip_text(s["quote"], 220, False),
            }
            for s in matching_samples
        ]

    if include_modeling:
        result["stages"] = stage_map.get(term.code, [])
        result["adoption_status"] = term.adoption_status or term.audit_status
        result["audit_status"] = term.audit_status
        if term.why_needed:
            result["why_needed"] = clip_text(term.why_needed, 200, full)
        result["inherited_schema_relations"] = schema_rels if full else schema_rels[:14]
        if kind == "entity" and bridged_rels:
            result["bridged_execution_relations"] = bridged_rels
        if kind in ("attribute", "parameter"):
            owners_list = getattr(term, "owners", []) or []
            result["owners"] = [format_code_label(c, name_by_code) for c in owners_list]
    return result
