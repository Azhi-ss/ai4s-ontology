"""In-process, scope-locked executor for `ontology_graph` retrieval, paths, and literature actions."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from workbench.meta_schema.models import OntologyBundle
from workbench.meta_schema.stage_gaps import (
    build_entity_ancestor_chains,
    extract_factual_gaps,
    read_gap_states_readonly as _read_gap_states_readonly,
)
from workbench.qa_engine.graph_explorer import (
    _iter_terms,
    _resolve_evidence_list,
    clean_source_note,
    find_relation_paths,
    is_placeholder_source,
    load_literature_samples,
    resolve_term_code,
    search_tbox,
)
from workbench.qa_engine.graph_loader import (
    clip_text,
    format_code_label,
    format_ref_short,
    load_cached_bundle,
    read_domain_display_name,
    read_maturity_summary,
    read_stage_assignments,
    read_stage_spec,
)
from workbench.qa_engine.graph_term_inspector import inspect_single_term_in_bundle
from workbench.qa_engine.literature_reader import (
    LiteratureAccessDeniedError,
    LiteratureNotFoundError,
    read_included_paper,
    search_included_literature,
)
from workbench.qa_engine.offline_bash import format_allowed_scopes_summary


class OntologyGraphExecutor:
    """In-process executor for `ontology_graph` strictly confined to session-locked scopes."""

    def __init__(
        self,
        *,
        data_dir: Path,
        allowed_scopes: list[dict[str, str]] | None = None,
        baseline_bundle: OntologyBundle | None = None,
    ) -> None:
        self.data_dir = data_dir.resolve()
        self.baseline_bundle = baseline_bundle
        self.sqlite_path = self.data_dir / ".workbench" / "state.sqlite3"
        self.scope_enforced = allowed_scopes is not None
        norm: list[tuple[str, str]] = []
        for sc in allowed_scopes or []:
            did = str(sc.get("domain_id") or "").strip()
            ver = str(sc.get("version") or "").strip()
            if did and (did, ver) not in norm:
                norm.append((did, ver))
        self.allowed_pairs = norm

    def _load_bundle(self, domain_id: str, version: str | None) -> OntologyBundle:
        # Builder supplies its actual in-memory baseline; 0.0.0 has no published release directory.
        baseline = self.baseline_bundle
        if (
            baseline is not None
            and baseline.domain_id == domain_id
            and (version is None or baseline.version == version)
        ):
            return baseline
        return load_cached_bundle(self.data_dir, domain_id, version)

    def _check_single_scope(self, domain_id: str, version: str | None) -> str | None:
        if not self.scope_enforced:
            return version
        if not self.allowed_pairs:
            raise PermissionError("越权查询被拒绝：当前会话未授权任何本体图谱范围。")
        summary = format_allowed_scopes_summary(self.allowed_pairs)
        matching = [ver for did, ver in self.allowed_pairs if did == domain_id]
        if not matching:
            raise PermissionError(
                f"越权查询被拒绝：图谱 '{domain_id}' 不在当前会话已锁定的范围内。当前已锁定图谱：{summary}"
            )
        explicit_versions = [v for v in matching if v]
        req_ver = (version or "").strip()
        if not req_ver:
            return explicit_versions[0] if explicit_versions else None
        if req_ver not in explicit_versions:
            raise PermissionError(
                f"越权查询被拒绝：版本 '{domain_id}@{req_ver}' 不在当前会话已锁定的范围内。当前已锁定图谱：{summary}"
            )
        return req_ver

    def _resolve_target_scopes(
        self, domain: str | None, version: str | None
    ) -> list[tuple[str, str | None]]:
        if self.scope_enforced and not self.allowed_pairs:
            raise PermissionError("越权查询被拒绝：当前会话未授权任何本体图谱范围。")

        req_dom = (domain or "").strip()
        req_ver = (version or "").strip() or None
        if req_dom:
            eff_ver = self._check_single_scope(req_dom, req_ver)
            return [(req_dom, eff_ver)]

        if self.scope_enforced and req_ver:
            matching = [(d, v) for d, v in self.allowed_pairs if v == req_ver]
            if not matching:
                summary = format_allowed_scopes_summary(self.allowed_pairs)
                raise PermissionError(
                    f"越权查询被拒绝：版本 '{req_ver}' 不在当前会话已锁定的范围内。当前已锁定图谱：{summary}"
                )
            return matching
        if self.scope_enforced:
            return [(d, v or None) for d, v in self.allowed_pairs]

        domains_root = self.data_dir / "domains"
        if not domains_root.is_dir():
            return []
        return [
            (d.name, None)
            for d in sorted(domains_root.iterdir())
            if d.is_dir() and (d / "domain.json").is_file()
        ]

    def _exec_overview(self, q: dict[str, Any]) -> dict[str, Any]:
        full = bool(q.get("full", False))
        include_modeling = bool(q.get("include_modeling", False))
        targets = self._resolve_target_scopes(q.get("domain"), q.get("version"))
        rows: list[dict[str, Any]] = []
        for did, ver in targets:
            bundle = self._load_bundle(did, ver)
            mod_counts: dict[str, int] = {}
            for _k, term in _iter_terms(bundle, include_deprecated=False):
                mname = term.module or bundle.domain_name or bundle.domain_id
                mod_counts[mname] = mod_counts.get(mname, 0) + 1
            counts_obj: dict[str, int] = {
                "entity_types": sum(
                    1 for e in bundle.entity_types if e.lifecycle_status != "deprecated"
                ),
                "relation_types": sum(
                    1 for r in bundle.relation_types if r.lifecycle_status != "deprecated"
                ),
                "properties": sum(
                    1 for p in bundle.properties if p.lifecycle_status != "deprecated"
                ),
                "parameter_catalog": sum(
                    1 for p in bundle.parameter_catalog if p.lifecycle_status != "deprecated"
                ),
                "sources": len(bundle.sources),
            }
            if include_modeling:
                counts_obj["unowned_parameters"] = sum(
                    1
                    for p in bundle.parameter_catalog
                    if p.lifecycle_status != "deprecated" and not p.owners
                )
            rows.append(
                {
                    "domain_id": bundle.domain_id,
                    "display_name": read_domain_display_name(
                        self.data_dir, did, bundle.domain_name
                    ),
                    "version": bundle.version,
                    "counts": counts_obj,
                    "modules": dict(
                        sorted(mod_counts.items(), key=lambda kv: (-kv[1], kv[0]))
                    ),
                    "maturity": read_maturity_summary(
                        self.data_dir, did, full=full, include_modeling=include_modeling
                    ),
                }
            )
        return {
            "ok": True,
            "action": "overview",
            "scope_locked": self.scope_enforced,
            "locked_scopes": [
                {"domain_id": d, "version": v} for d, v in self.allowed_pairs
            ],
            "graphs": rows,
        }

    def _exec_search(self, q: dict[str, Any]) -> dict[str, Any]:
        kw = str(q.get("query") or q.get("term") or "").strip()
        if not kw:
            return {"ok": False, "action": "search", "error": "search requires non-empty `query`."}
        full = bool(q.get("full", False))
        include_modeling = bool(q.get("include_modeling", False))
        kind_filter = str(q.get("kind") or "").strip().lower() or None
        limit = max(1, min(int(q.get("limit") or 12), 50))
        targets = self._resolve_target_scopes(q.get("domain"), q.get("version"))
        sx = self.sqlite_path if self.sqlite_path.is_file() else None

        all_hits: list[dict[str, Any]] = []
        for did, ver in targets:
            bundle = self._load_bundle(did, ver)
            placeholder_ids = {s.id for s in bundle.sources if is_placeholder_source(s)}
            name_by_code = {
                t.code: t.name for _, t in _iter_terms(bundle, include_deprecated=False)
            }
            term_by_code = {
                t.code: t for _, t in _iter_terms(bundle, include_deprecated=False)
            }
            raw_hits = search_tbox(sx, bundle, kw, limit=limit * 2)
            kept = 0
            for h in raw_hits:
                if kind_filter and h["kind"] != kind_filter:
                    continue
                kept += 1
                evs = [
                    ev
                    for ev in (h.get("evidence") or [])
                    if ev.get("source_id") not in placeholder_ids
                ]
                compact_evs = (
                    evs
                    if full
                    else [
                        {
                            k: v
                            for k, v in {
                                "source_id": ev.get("source_id") or "",
                                "doi": ev.get("doi"),
                                "location": ev.get("location") or "",
                                "quote": (
                                    str(ev.get("quote") or "")
                                    if (ev.get("quote_kind") or "verbatim_quote")
                                    == "verbatim_quote"
                                    else clip_text(str(ev.get("quote") or ""), 160, False)
                                ),
                                "quote_kind": (
                                    ev.get("quote_kind") or "verbatim_quote"
                                    if ev.get("quote")
                                    else ""
                                ),
                            }.items()
                            if v
                        }
                        for ev in evs[:2]
                    ]
                )
                raw_term = term_by_code.get(h["code"])
                owners_raw = getattr(raw_term, "owners", None) if raw_term is not None else None
                row: dict[str, Any] = {
                    "domain_id": bundle.domain_id,
                    "version": bundle.version,
                    "code": h["code"],
                    "name": h["name"],
                    "kind": h["kind"],
                    "definition": clip_text(str(h.get("definition") or ""), 140, full),
                }
                if h.get("module"):
                    row["module"] = h["module"]
                if h.get("units"):
                    row["units"] = h["units"]
                if h.get("datatype"):
                    row["datatype"] = h["datatype"]
                if include_modeling and owners_raw is not None:
                    row["owners"] = [format_code_label(c, name_by_code) for c in owners_raw]
                clean_note = clean_source_note(h.get("source_note"), placeholder_ids)
                if clean_note:
                    row["source_note"] = clip_text(clean_note, 90, full)
                if compact_evs:
                    row["evidence"] = compact_evs
                all_hits.append(row)
                if kept >= limit:
                    break

        return {
            "ok": True,
            "action": "search",
            "query": kw,
            "total": len(all_hits),
            "hits": all_hits,
        }

    def _inspect_single_term_in_bundle(
        self,
        bundle: OntologyBundle,
        dom_dir: Path,
        stage_map: dict[str, list[str]],
        raw_term_query: str,
        full: bool,
        include_modeling: bool = False,
    ) -> dict[str, Any] | None:
        sx = self.sqlite_path if self.sqlite_path.is_file() else None
        return inspect_single_term_in_bundle(
            bundle=bundle,
            dom_dir=dom_dir,
            stage_map=stage_map,
            raw_term_query=raw_term_query,
            full=full,
            include_modeling=include_modeling,
            sqlite_path=sx,
        )

    def _exec_inspect(self, q: dict[str, Any]) -> dict[str, Any]:
        raw_terms: list[str] = []
        if isinstance(q.get("term"), str) and q["term"].strip():
            raw_terms.append(q["term"].strip())
        if isinstance(q.get("terms"), list):
            for t in q["terms"]:
                s = str(t or "").strip()
                if s and s not in raw_terms:
                    raw_terms.append(s)
        if not raw_terms and isinstance(q.get("query"), str) and q["query"].strip():
            raw_terms.append(q["query"].strip())
        if not raw_terms:
            return {"ok": False, "action": "inspect", "error": "inspect requires `term` or `terms`."}

        raw_terms = raw_terms[:12]
        full = bool(q.get("full", False))
        include_modeling = bool(q.get("include_modeling", False))
        targets = self._resolve_target_scopes(q.get("domain"), q.get("version"))

        items: list[dict[str, Any]] = []
        not_found: list[str] = []
        for t_query in raw_terms:
            matched_any = False
            for did, ver in targets:
                bundle = self._load_bundle(did, ver)
                dom_dir = self.data_dir / "domains" / did
                stage_map = (
                    read_stage_assignments(self.data_dir, did, bundle)
                    if include_modeling
                    else {}
                )
                inspected = self._inspect_single_term_in_bundle(
                    bundle,
                    dom_dir,
                    stage_map,
                    t_query,
                    full,
                    include_modeling=include_modeling,
                )
                if inspected is not None:
                    items.append(inspected)
                    matched_any = True
            if not matched_any:
                not_found.append(t_query)

        if len(raw_terms) == 1 and len(items) == 1 and not not_found:
            return {"ok": True, "action": "inspect", **items[0]}
        return {
            "ok": bool(items),
            "action": "inspect",
            "found": bool(items),
            "inspected_count": len(items),
            "items": items,
            **({"not_found": not_found} if not_found else {}),
        }

    def _exec_paths(self, q: dict[str, Any]) -> dict[str, Any]:
        start_q = str(q.get("start") or q.get("term") or "").strip()
        if not start_q:
            return {"ok": False, "action": "paths", "error": "paths requires `start`."}
        target_q = str(q.get("target") or "").strip() or None
        stage_q = str(q.get("stage") or "").strip() or None
        max_hops = max(1, min(int(q.get("max_hops") or 5), 8))
        include_schema = bool(q.get("include_schema", False))
        include_modeling = bool(q.get("include_modeling", False))
        full = bool(q.get("full", False))
        targets = self._resolve_target_scopes(q.get("domain"), q.get("version"))
        sx = self.sqlite_path if self.sqlite_path.is_file() else None

        scope_results: list[dict[str, Any]] = []
        for did, ver in targets:
            bundle = self._load_bundle(did, ver)
            dom_dir = self.data_dir / "domains" / did
            stage_map = read_stage_assignments(self.data_dir, did, bundle)
            start_code = resolve_term_code(bundle, start_q, sx)
            if not start_code:
                scope_results.append(
                    {
                        "domain_id": bundle.domain_id,
                        "version": bundle.version,
                        "paths": [],
                        "error": f"Start concept not found: {start_q}",
                    }
                )
                continue
            target_code = resolve_term_code(bundle, target_q, sx) if target_q else None
            if target_q and not target_code:
                scope_results.append(
                    {
                        "domain_id": bundle.domain_id,
                        "version": bundle.version,
                        "start_code": start_code,
                        "paths": [],
                        "error": f"Target concept not found: {target_q}",
                    }
                )
                continue

            active_terms = {t.code: t for _, t in _iter_terms(bundle, include_deprecated=False)}
            name_by_code = {c: t.name for c, t in active_terms.items()}
            code_by_name = {t.name: c for c, t in active_terms.items()}
            start_term = active_terms[start_code]
            target_term = active_terms.get(target_code) if target_code else None

            recorded_paths = find_relation_paths(
                bundle=bundle,
                start_code=start_code,
                target_code=target_code,
                target_stage_or_kind=stage_q,
                max_hops=max_hops,
                max_results=10,
                stage_assignments=stage_map,
                include_schema_constraints=False,
            )

            sample_paths: list[dict[str, Any]] = []
            for smp in load_literature_samples(dom_dir):
                for tri in smp["triples"]:
                    if not isinstance(tri, list) or len(tri) != 3:
                        continue
                    subj, pred, obj = str(tri[0]).strip(), str(tri[1]).strip(), str(tri[2]).strip()
                    if not (subj == start_term.name or obj == start_term.name):
                        continue
                    if target_term is not None and not (
                        subj == target_term.name or obj == target_term.name
                    ):
                        continue
                    subj_code = code_by_name.get(subj)
                    obj_code = code_by_name.get(obj)
                    subj_label = f"{subj}({subj_code})" if subj_code else subj
                    obj_label = f"{obj}({obj_code})" if obj_code else obj
                    sample_paths.append(
                        {
                            "hops": 1,
                            "layer": "literature_sample",
                            "source_kind": "literature_extraction_sample",
                            "provenance_note": "文献抽取样例（非发布版正式连边）",
                            "doi": smp["doi"],
                            "location": smp["location"],
                            "summary": f"{subj} --[{pred}]--> {obj}",
                            "nodes": [
                                {"code": subj_code, "name": subj},
                                {"code": obj_code, "name": obj},
                            ],
                            "edges": [f"{subj_label} -[{pred}]-> {obj_label}"],
                        }
                    )

            def _compact_path(p: dict[str, Any]) -> dict[str, Any]:
                if full and (include_modeling or include_schema):
                    return p
                out_p: dict[str, Any] = {
                    "hops": p["hops"],
                    "summary": p["summary"],
                    "nodes": [{"code": n["code"], "name": n["name"]} for n in p.get("nodes", [])],
                    "edges": [
                        f"{e['from_name']}({e['from_code']}) -[{e['relation_name']}({e['relation_code']})]-> {e['to_name']}({e['to_code']})"
                        for e in p.get("edges", [])
                    ],
                }
                if include_modeling or include_schema:
                    out_p["layer"] = p.get("layer", "recorded")
                    if p.get("note"):
                        out_p["note"] = p["note"]
                return out_p

            out_paths = [_compact_path(p) for p in recorded_paths] + sample_paths
            payload_p: dict[str, Any] = {
                "domain_id": bundle.domain_id,
                "version": bundle.version,
                "start_code": start_code,
                "target_code": target_code,
                "paths": out_paths,
            }

            if target_code or stage_q:
                all_schema = find_relation_paths(
                    bundle=bundle,
                    start_code=start_code,
                    target_code=target_code,
                    target_stage_or_kind=stage_q,
                    max_hops=max_hops,
                    max_results=10,
                    stage_assignments=stage_map,
                    include_schema_constraints=True,
                )
                rec_sigs = {p["summary"] for p in recorded_paths}
                schema_only = [
                    _compact_path(p) for p in all_schema if p["summary"] not in rec_sigs
                ]
                if include_schema:
                    payload_p["paths"] = out_paths + schema_only
                elif include_modeling and schema_only:
                    payload_p["schema_constraint_paths"] = schema_only
            elif include_schema or include_modeling:
                anc_chains = build_entity_ancestor_chains(bundle)
                anc_codes = set(anc_chains.get(start_code, [start_code]))
                allowed_rels: list[dict[str, Any]] = []
                for r in bundle.relation_types:
                    if r.lifecycle_status == "deprecated":
                        continue
                    if any(c in anc_codes for c in r.source) or any(
                        c in anc_codes for c in r.target
                    ):
                        allowed_rels.append(
                            {
                                "code": r.code,
                                "name": r.name,
                                "note": "本体约束，不是事实",
                                "source": [format_code_label(c, name_by_code) for c in r.source],
                                "target": [format_code_label(c, name_by_code) for c in r.target],
                            }
                        )
                if allowed_rels:
                    payload_p["allowed_schema_relations"] = (
                        allowed_rels if full else allowed_rels[:14]
                    )
            scope_results.append(payload_p)

        if len(scope_results) == 1:
            return {"ok": True, "action": "paths", **scope_results[0]}
        return {"ok": True, "action": "paths", "scopes": scope_results}

    def _exec_relations(self, q: dict[str, Any]) -> dict[str, Any]:
        kw = str(q.get("query") or "").strip().lower()
        full = bool(q.get("full", False))
        include_modeling = bool(q.get("include_modeling", False))
        targets = self._resolve_target_scopes(q.get("domain"), q.get("version"))
        if not targets:
            return {"ok": False, "action": "relations", "error": "No target scope available."}

        scope_rows: list[dict[str, Any]] = []
        for did, ver in targets:
            bundle = self._load_bundle(did, ver)
            placeholder_ids = {s.id for s in bundle.sources if is_placeholder_source(s)}
            source_doi_by_id = {s.id: s.doi for s in bundle.sources if s.doi}
            name_by_code = {
                t.code: t.name for _, t in _iter_terms(bundle, include_deprecated=False)
            }

            rel_rows: list[dict[str, Any]] = []
            for r in bundle.relation_types:
                if r.lifecycle_status == "deprecated":
                    continue
                src_labels = [format_code_label(c, name_by_code) for c in r.source]
                tgt_labels = [format_code_label(c, name_by_code) for c in r.target]
                hay = f"{r.code} {r.name} {r.definition} {' '.join(src_labels)} {' '.join(tgt_labels)}".lower()
                if kw and kw not in hay:
                    continue
                real_evs = [
                    ev
                    for ev in _resolve_evidence_list(r, source_doi_by_id)
                    if ev.get("source_id") not in placeholder_ids
                ]
                item: dict[str, Any] = {
                    "code": r.code,
                    "name": r.name,
                    "definition": clip_text(r.definition, 140, full),
                    "source": src_labels,
                    "target": tgt_labels,
                }
                if real_evs:
                    item["ref"] = format_ref_short(real_evs, "")
                elif include_modeling:
                    item["note"] = "本体约束，不是事实"
                rel_rows.append(item)

            scope_payload: dict[str, Any] = {
                "domain_id": bundle.domain_id,
                "version": bundle.version,
                "total_relations": len(rel_rows),
                "relation_types": rel_rows if full else rel_rows[:45],
            }
            if include_modeling:
                unowned_params: list[dict[str, Any]] = []
                for p in bundle.parameter_catalog:
                    if p.lifecycle_status == "deprecated" or p.owners:
                        continue
                    if kw and kw not in f"{p.code} {p.name} {p.definition}".lower():
                        continue
                    p_evs = [
                        ev
                        for ev in _resolve_evidence_list(p, source_doi_by_id)
                        if ev.get("source_id") not in placeholder_ids
                    ]
                    unowned_params.append(
                        {
                            "code": p.code,
                            "name": p.name,
                            "units": p.units,
                            "ref": format_ref_short(
                                p_evs, clean_source_note(p.source_note, placeholder_ids)
                            ),
                        }
                    )
                scope_payload["unowned_parameters_count"] = len(unowned_params)
                scope_payload["unowned_parameters"] = (
                    unowned_params if full else unowned_params[:20]
                )
            scope_rows.append(scope_payload)

        return self._format_scope_rows("relations", scope_rows)

    def _exec_samples(self, q: dict[str, Any]) -> dict[str, Any]:
        kw = str(q.get("query") or q.get("term") or "").strip().lower()
        full = bool(q.get("full", False))
        limit = max(1, min(int(q.get("limit") or 12), 50))
        targets = self._resolve_target_scopes(q.get("domain"), q.get("version"))

        rows: list[dict[str, Any]] = []
        for did, ver in targets:
            bundle = self._load_bundle(did, ver)
            for smp in load_literature_samples(self.data_dir / "domains" / did):
                if kw:
                    hay = " ".join(
                        [
                            smp["doi"],
                            smp["location"],
                            smp["quote"],
                            json.dumps(smp["triples"], ensure_ascii=False),
                            " ".join(str(p) for p in smp["parameters"]),
                        ]
                    ).lower()
                    if kw not in hay:
                        continue
                rows.append(
                    {
                        "domain_id": bundle.domain_id,
                        "version": bundle.version,
                        "source_kind": "literature_extraction_sample",
                        "provenance_note": "文献抽取样例（非发布版正式连边）",
                        "doi": smp["doi"],
                        "location": smp["location"],
                        "triples": smp["triples"],
                        "parameters": smp["parameters"],
                        "quote": smp["quote"] if full else clip_text(smp["quote"], 220, False),
                    }
                )
                if len(rows) >= limit:
                    break

        return {
            "ok": True,
            "action": "samples",
            "source_kind": "literature_extraction_sample",
            "total": len(rows),
            "samples": rows,
        }

    def _exec_gaps(self, q: dict[str, Any]) -> dict[str, Any]:
        stage_filter = str(q.get("stage") or "").strip() or None
        kw = str(q.get("query") or q.get("term") or "").strip().lower()
        full = bool(q.get("full", False))
        include_modeling = bool(q.get("include_modeling", False))
        limit = max(1, min(int(q.get("limit") or 20), 60))
        targets = self._resolve_target_scopes(q.get("domain"), q.get("version"))
        if not targets:
            return {"ok": False, "action": "gaps", "error": "No target scope available."}

        scope_rows: list[dict[str, Any]] = []
        for did, ver in targets:
            bundle = self._load_bundle(did, ver)
            dom_dir = self.data_dir / "domains" / did
            spec = read_stage_spec(self.data_dir, did)
            gap_states = _read_gap_states_readonly(self.sqlite_path, did)
            all_gaps = extract_factual_gaps(dom_dir, bundle, spec, gap_states)

            filtered = []
            for g in all_gaps:
                if stage_filter and g.stage != stage_filter:
                    continue
                if kw and kw not in f"{g.target_code or ''} {g.target_name} {g.summary}".lower():
                    continue
                filtered.append(g)

            counts_by_type: dict[str, int] = {}
            for g in filtered:
                counts_by_type[g.gap_type] = counts_by_type.get(g.gap_type, 0) + 1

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
                        "target_name": g.target_name or None,
                        "summary": g.summary,
                        "confirmation_state": g.confirmation_state,
                    }.items()
                    if v is not None
                }
                for g in (filtered if full else filtered[:limit])
            ]
            scope_rows.append(
                {
                    "domain_id": bundle.domain_id,
                    "version": bundle.version,
                    "maturity": read_maturity_summary(
                        self.data_dir, did, full=full, include_modeling=include_modeling
                    ),
                    "counts_by_type": counts_by_type,
                    "total_gaps": len(filtered),
                    "gaps": out_gaps,
                }
            )

        return self._format_scope_rows("gaps", scope_rows)

    def _exec_rules(self, q: dict[str, Any]) -> dict[str, Any]:
        kw = str(q.get("query") or "").strip().lower()
        full = bool(q.get("full", False))
        targets = self._resolve_target_scopes(q.get("domain"), q.get("version"))
        if not targets:
            return {"ok": False, "action": "rules", "error": "No target scope available."}

        scope_rows: list[dict[str, Any]] = []
        for did, ver in targets:
            bundle = self._load_bundle(did, ver)
            rpath = (
                self.data_dir / "domains" / did / "releases" / bundle.version / "domain-rules.txt"
            )
            rules_text = (
                rpath.read_text(encoding="utf-8")
                if rpath.is_file()
                else (bundle.domain_rules or "")
            )
            if kw:
                paragraphs = [blk.strip() for blk in rules_text.split("\n\n") if blk.strip()]
                matched = [blk for blk in paragraphs if kw in blk.lower()]
                if not matched:
                    matched = [
                        line for line in rules_text.splitlines() if kw in line.lower()
                    ]
                shown = "\n\n".join(matched)
            else:
                shown = rules_text if full else clip_text(rules_text, 4500, False)

            scope_rows.append(
                {
                    "domain_id": bundle.domain_id,
                    "version": bundle.version,
                    "total_chars": len(rules_text),
                    "rules_text": shown,
                }
            )

        return self._format_scope_rows("rules", scope_rows)

    def _exec_papers(self, q: dict[str, Any]) -> dict[str, Any]:
        targets = self._resolve_target_scopes(q.get("domain"), q.get("version"))
        if not targets:
            return {"ok": False, "action": "papers", "error": "No target scope available."}
        sx = self.sqlite_path if self.sqlite_path.is_file() else None
        payload = search_included_literature(
            data_dir=self.data_dir,
            scopes=targets,
            query=str(q.get("query") or "").strip() or None,
            source_id=str(q.get("source_id") or "").strip() or None,
            doi=str(q.get("doi") or "").strip() or None,
            concept=str(q.get("term") or "").strip() or None,
            limit=max(1, min(int(q.get("limit") or 12), 50)),
            full=bool(q.get("full", False)),
            sqlite_path=sx,
        )
        return {"ok": True, "action": "papers", **payload}

    def _exec_paper(self, q: dict[str, Any]) -> dict[str, Any]:
        sid = str(q.get("source_id") or q.get("term") or "").strip()
        if not sid:
            return {"ok": False, "action": "paper", "error": "paper requires `source_id`."}
        targets = self._resolve_target_scopes(q.get("domain"), q.get("version"))
        if not targets:
            return {"ok": False, "action": "paper", "error": "No target scope available."}
        last_err: Exception | None = None
        for did, ver in targets:
            try:
                res = read_included_paper(
                    data_dir=self.data_dir,
                    domain_id=did,
                    source_id=sid,
                    version=ver,
                    toc_only=bool(q.get("toc", False)),
                    section=str(q.get("section") or "").strip() or None,
                    location=str(q.get("location") or "").strip() or None,
                    paragraphs=str(q.get("paragraphs") or "").strip() or None,
                    page=str(q.get("page") or "").strip() or None,
                    quote=str(q.get("quote") or q.get("query") or "").strip() or None,
                    window=int(q.get("window") if q.get("window") is not None else 1),
                    full=bool(q.get("full", False)),
                )
                return {"ok": True, "action": "paper", **res}
            except LiteratureAccessDeniedError:
                raise
            except LiteratureNotFoundError as exc:
                last_err = exc
                continue
        if last_err is not None:
            raise last_err
        return {"ok": False, "action": "paper", "error": f"Paper not found: {sid}"}

    @staticmethod
    def _format_scope_rows(action: str, scope_rows: list[dict[str, Any]]) -> dict[str, Any]:
        if len(scope_rows) == 1:
            return {"ok": True, "action": action, **scope_rows[0]}
        return {"ok": True, "action": action, "scopes": scope_rows}

    def execute_single(self, q: dict[str, Any]) -> dict[str, Any]:
        act = str(q.get("action") or "overview").strip().lower()
        handlers = {
            "overview": self._exec_overview,
            "search": self._exec_search,
            "inspect": self._exec_inspect,
            "paths": self._exec_paths,
            "relations": self._exec_relations,
            "samples": self._exec_samples,
            "gaps": self._exec_gaps,
            "rules": self._exec_rules,
            "papers": self._exec_papers,
            "paper": self._exec_paper,
        }
        handler = handlers.get(act)
        if handler is None:
            return {
                "ok": False,
                "action": act,
                "error": f"Unknown action {act!r}; choose {'|'.join(handlers)}.",
            }
        try:
            return handler(q)
        except (PermissionError, LiteratureAccessDeniedError) as exc:
            return {
                "ok": False,
                "action": act,
                "error": str(exc),
                "allowed_scopes": format_allowed_scopes_summary(self.allowed_pairs),
            }
        except (FileNotFoundError, LiteratureNotFoundError, ValueError) as exc:
            return {"ok": False, "action": act, "error": str(exc)}

    def execute(self, args: dict[str, Any]) -> tuple[dict[str, Any], int]:
        queries = args.get("queries")
        if isinstance(queries, list) and queries:
            results = [
                self.execute_single(sub)
                for sub in queries[:10]
                if isinstance(sub, dict)
            ]
            any_ok = any(bool(r.get("ok")) for r in results)
            return (
                {
                    "ok": any_ok,
                    "action": "batch",
                    "batch_count": len(results),
                    "results": results,
                },
                0 if any_ok else 1,
            )

        res = self.execute_single(args)
        return res, (0 if res.get("ok") else 1)
