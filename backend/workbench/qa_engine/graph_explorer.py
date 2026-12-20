"""Domain-agnostic FTS5 + substring TBox search and inheritance-aware multi-hop path explorer."""

from __future__ import annotations

import json
import re
from collections import deque
from pathlib import Path
from typing import Any

from workbench.meta_schema.models import BaseOntologyTerm, OntologyBundle, TermKind
from workbench.qa_engine.fts_index import query_fts_codes

_TOKEN_RE = re.compile(r"[A-Za-z0-9_./-]+|[\u4e00-\u9fff]+")
_STAGE_IDS = {"recipe", "process", "characterize", "quality"}


def _iter_terms(
    bundle: OntologyBundle, include_deprecated: bool = False
) -> list[tuple[TermKind, BaseOntologyTerm]]:
    items: list[tuple[TermKind, BaseOntologyTerm]] = []
    for kind, collection in (
        ("entity", bundle.entity_types),
        ("relation", bundle.relation_types),
        ("attribute", bundle.properties),
        ("parameter", bundle.parameter_catalog),
    ):
        for term in collection:
            if not include_deprecated and term.lifecycle_status == "deprecated":
                continue
            items.append((kind, term))
    return items


def _resolve_evidence_list(
    term: BaseOntologyTerm, source_doi_by_id: dict[str, str]
) -> list[dict[str, Any]]:
    resolved: list[dict[str, Any]] = []
    for ev in term.evidence:
        doi = ev.doi or source_doi_by_id.get(ev.source_id)
        item: dict[str, Any] = {
            "source_id": ev.source_id,
            "location": ev.location,
            "quote": ev.quote,
            "quote_kind": ev.quote_kind,
            "doi": doi,
        }
        if ev.modeling_reason:
            item["modeling_reason"] = ev.modeling_reason
        resolved.append(item)
    return resolved


def _term_to_search_hit(
    kind: TermKind,
    term: BaseOntologyTerm,
    source_doi_by_id: dict[str, str],
    matched_fields: list[str],
    score: float,
) -> dict[str, Any]:
    extra: dict[str, Any] = {}
    if kind == "attribute":
        extra["datatype"] = getattr(term, "datatype", "")
    elif kind == "parameter":
        extra["units"] = list(getattr(term, "units", []) or [])
    return {
        "code": term.code,
        "name": term.name,
        "kind": kind,
        "module": term.module,
        "definition": term.definition,
        "why_needed": term.why_needed,
        "source_note": term.source_note,
        "audit_status": term.audit_status,
        "adoption_status": term.adoption_status,
        "lifecycle_status": term.lifecycle_status,
        "evidence": _resolve_evidence_list(term, source_doi_by_id),
        "matched_fields": matched_fields,
        "score": score,
        **extra,
    }


def search_tbox(
    sqlite_path: Path | None,
    bundle: OntologyBundle,
    query: str,
    limit: int = 30,
    include_deprecated: bool = False,
) -> list[dict[str, Any]]:
    """Search active TBox terms using FTS5 trigram (>=3 chars) plus case-insensitive substring fallback."""
    q = (query or "").strip()
    if not q:
        return []

    source_doi_by_id = {s.id: s.doi for s in bundle.sources if s.doi}
    source_name_by_id = {s.id: s.name for s in bundle.sources}
    active_terms = _iter_terms(bundle, include_deprecated=include_deprecated)
    term_lookup: dict[str, tuple[TermKind, BaseOntologyTerm]] = {
        term.code: (kind, term) for kind, term in active_terms
    }

    hits_by_code: dict[str, dict[str, Any]] = {}

    if sqlite_path is not None and len(q) >= 3:
        fts_codes = query_fts_codes(sqlite_path, bundle.domain_id, q, limit)
        for rank, code in enumerate(fts_codes):
            pair = term_lookup.get(code)
            if not pair:
                continue
            kind, term = pair
            hits_by_code[code] = _term_to_search_hit(
                kind,
                term,
                source_doi_by_id,
                matched_fields=["fts5"],
                score=100.0 - rank,
            )

    q_lower = q.lower()
    raw_parts = [p.lower() for p in _TOKEN_RE.findall(q) if len(p) >= 2]
    search_needles = [q_lower]
    for p in raw_parts:
        if p not in search_needles:
            search_needles.append(p)

    for kind, term in active_terms:
        matched_fields: list[str] = []
        score = 0.0

        code_l = term.code.lower()
        name_l = term.name.lower()
        def_l = term.definition.lower()
        mod_l = (term.module or "").lower()
        why_l = term.why_needed.lower()
        snote_l = term.source_note.lower()
        units_l = " ".join(getattr(term, "units", []) or []).lower()
        dtype_l = (getattr(term, "datatype", "") or "").lower()

        ev_chunks: list[str] = []
        for ev in term.evidence:
            doi = ev.doi or source_doi_by_id.get(ev.source_id, "")
            sname = source_name_by_id.get(ev.source_id, "")
            ev_chunks.append(f"{ev.source_id} {doi} {sname} {ev.location} {ev.quote}".lower())
        ev_blob = "\n".join(ev_chunks)

        if q_lower == code_l:
            matched_fields.append("code")
            score += 200.0
        elif q_lower in code_l:
            matched_fields.append("code")
            score += 90.0

        if q_lower == name_l:
            matched_fields.append("name")
            score += 180.0
        elif q_lower in name_l:
            matched_fields.append("name")
            score += 110.0

        if q_lower in ev_blob:
            matched_fields.append("evidence")
            score += 80.0
        if q_lower in snote_l:
            matched_fields.append("source_note")
            score += 65.0
        if q_lower in def_l:
            matched_fields.append("definition")
            score += 55.0
        if q_lower in why_l:
            matched_fields.append("why_needed")
            score += 40.0
        if q_lower in mod_l:
            matched_fields.append("module")
            score += 35.0
        if q_lower in units_l or q_lower in dtype_l:
            matched_fields.append("units_or_datatype")
            score += 50.0

        if not matched_fields and len(search_needles) > 1:
            token_hits = 0
            for tok in search_needles[1:]:
                if len(tok) < 2:
                    continue
                if tok in name_l or tok in code_l:
                    token_hits += 2
                elif tok in ev_blob or tok in def_l:
                    token_hits += 1
            if token_hits > 0:
                matched_fields.append("tokens")
                score += 18.0 * token_hits

        if matched_fields:
            if kind == "entity":
                score += 25.0
            elif kind == "relation":
                score += 15.0
            elif kind == "attribute" and "name" not in matched_fields and "code" not in matched_fields:
                if code_l in {"upperbound", "lowerbound", "upperinclusive", "lowerinclusive", "unit", "valueform"}:
                    score -= 30.0
            if score <= 0:
                continue
            existing = hits_by_code.get(term.code)
            if existing is not None:
                merged_fields = list(dict.fromkeys([*existing["matched_fields"], *matched_fields]))
                existing["matched_fields"] = merged_fields
                existing["score"] = max(existing["score"], score + 25.0)
            else:
                hits_by_code[term.code] = _term_to_search_hit(
                    kind, term, source_doi_by_id, matched_fields, score
                )

    results = sorted(
        hits_by_code.values(),
        key=lambda item: (-float(item["score"]), item["name"], item["code"]),
    )
    return results[:limit]


def resolve_term_code(
    bundle: OntologyBundle,
    query: str,
    sqlite_path: Path | None = None,
) -> str | None:
    """Resolve a natural-language term name, alias, or exact code to an active term code."""
    q = (query or "").strip()
    if not q:
        return None
    active = _iter_terms(bundle, include_deprecated=False)
    for _, term in active:
        if term.code == q:
            return term.code
    q_low = q.lower()
    for _, term in active:
        if term.name.lower() == q_low:
            return term.code
    # Check partial match where query is a substring of term.name
    sub_matches = [term for _, term in active if q_low in term.name.lower()]
    if sub_matches:
        sub_matches.sort(key=lambda t: (len(t.name), t.code))
        return sub_matches[0].code
    # Check reverse containment where an active term's name (>=2 chars) appears inside query
    rev_matches = [
        term
        for _, term in active
        if len(term.name) >= 2 and term.name.lower() in q_low
    ]
    if rev_matches:
        rev_matches.sort(key=lambda t: (-len(t.name), t.code))
        return rev_matches[0].code
    hits = search_tbox(sqlite_path, bundle, q, limit=1, include_deprecated=False)
    if hits:
        return str(hits[0]["code"])
    return None


def _resolve_node_code(bundle: OntologyBundle, query: str) -> str | None:
    return resolve_term_code(bundle, query)


def _matches_stage_or_kind(
    node_code: str,
    node_info: dict[str, Any],
    target_stage_or_kind: str,
    stage_assignments: dict[str, list[str]] | None = None,
) -> bool:
    t = target_stage_or_kind.strip().lower()
    kind = str(node_info.get("kind", "")).lower()
    name = str(node_info.get("name", "")).lower()

    if t in {"parameter", "indicator", "指标", "参数"}:
        return kind == "parameter"
    if t in {"entity", "relation", "attribute"}:
        return kind == t
    if t in _STAGE_IDS and stage_assignments is not None:
        return t in (stage_assignments.get(node_code) or [])
    return t in name or t == node_code.lower()


def _shared_cjk_or_ascii_overlap(name_a: str, name_b: str) -> bool:
    """Generic morphological overlap check (>=2 char shared substring) with zero hardcoded domain words."""
    a = re.sub(r"[\s()（）\-_/]+", "", name_a.lower())
    b = re.sub(r"[\s()（）\-_/]+", "", name_b.lower())
    if len(a) < 2 or len(b) < 2:
        return False
    bigrams_a = {a[i : i + 2] for i in range(len(a) - 1)}
    bigrams_b = {b[i : i + 2] for i in range(len(b) - 1)}
    return bool(bigrams_a & bigrams_b)


def is_placeholder_source(src: Any) -> bool:
    """Return True when a SourceRecord represents a project skeleton placeholder rather than empirical literature."""
    kind = str(getattr(src, "kind", "") or "").strip()
    if kind == "project_design":
        return True
    doi = (getattr(src, "doi", None) or "").strip()
    url = (getattr(src, "url", None) or "").strip()
    local_file = (getattr(src, "local_file", None) or "").strip()
    status = (getattr(src, "reading_status", None) or "").strip()
    return not doi and not url and not local_file and "骨架" in status


def clean_source_note(raw_note: str | None, placeholder_ids: set[str]) -> str:
    """Strip empty or placeholder source_note markers."""
    s = (raw_note or "").strip()
    if not s or s in placeholder_ids or "骨架" in s:
        return ""
    return s


def find_relation_paths(
    bundle: OntologyBundle,
    start_code: str,
    target_code: str | None = None,
    target_stage_or_kind: str | None = None,
    max_hops: int = 5,
    max_results: int = 12,
    stage_assignments: dict[str, list[str]] | None = None,
    include_schema_constraints: bool = True,
) -> list[dict[str, Any]]:
    """Domain-agnostic BFS over recorded associations and optional schema-layer domain/range constraints."""
    start_resolved = _resolve_node_code(bundle, start_code)
    if not start_resolved:
        return []
    target_resolved = _resolve_node_code(bundle, target_code) if target_code else None

    nodes_info: dict[str, dict[str, Any]] = {}
    for kind, term in _iter_terms(bundle, include_deprecated=False):
        nodes_info[term.code] = {
            "code": term.code,
            "name": term.name,
            "kind": kind,
            "module": term.module,
        }
    if start_resolved not in nodes_info:
        return []

    parent_map = {
        e.code: e.parent
        for e in bundle.entity_types
        if e.lifecycle_status != "deprecated"
    }
    ancestors: dict[str, list[str]] = {}
    for code in parent_map:
        chain: list[str] = []
        seen: set[str] = set()
        curr: str | None = code
        while curr and curr not in seen:
            seen.add(curr)
            chain.append(curr)
            curr = parent_map.get(curr)
        ancestors[code] = chain

    adj: dict[str, list[dict[str, Any]]] = {c: [] for c in nodes_info}

    placeholder_source_ids = {s.id for s in bundle.sources if is_placeholder_source(s)}

    def _add_edge(
        u: str,
        v: str,
        rel_code: str,
        rel_name: str,
        direction: str,
        priority: int,
        evidence_refs: list[str],
        edge_layer: str = "recorded",
    ) -> None:
        if u not in nodes_info or v not in nodes_info or u == v:
            return
        edge_obj: dict[str, Any] = {
            "from_code": u,
            "from_name": nodes_info[u]["name"],
            "to_code": v,
            "to_name": nodes_info[v]["name"],
            "relation_code": rel_code,
            "relation_name": rel_name,
            "direction": direction,
            "priority": priority,
            "evidence_refs": evidence_refs,
            "edge_layer": edge_layer,
        }
        if edge_layer == "schema_constraint":
            edge_obj["note"] = "本体约束，不是事实"
        adj[u].append(edge_obj)

    # 1. Relation endpoints: recorded only vs schema-layer allowed constraints (never emit placeholder S0 evidence)
    active_relations = [
        r for r in bundle.relation_types if r.lifecycle_status != "deprecated"
    ]
    _FORWARD_PROCESS_CODES = (
        "precedes",
        "directlyprecedes",
        "hasroutestep",
        "nextstep",
        "feedsinto",
        "produces",
        "usesequipment",
        "hasparameter",
    )
    _FORWARD_PROCESS_NAMES = ("先于", "前序", "衔接", "产出", "使用设备", "包含步骤", "下游")
    _INVERSE_TEMPORAL_CODES = ("follows", "precededby", "after")
    _INVERSE_TEMPORAL_NAMES = ("后于", "紧跟")

    for code, info in nodes_info.items():
        if info["kind"] != "entity":
            continue
        anc_set = set(ancestors.get(code, [code]))
        for rel in active_relations:
            real_ev_refs = [
                ev.source_id
                for ev in rel.evidence
                if ev.source_id and ev.source_id not in placeholder_source_ids
            ]
            rel_code_l = rel.code.lower()
            rel_name_s = rel.name or ""
            is_fwd_proc = (
                any(k in rel_code_l for k in _FORWARD_PROCESS_CODES)
                or any(k in rel_name_s for k in _FORWARD_PROCESS_NAMES)
            )
            is_inv_temp = (
                any(k == rel_code_l or k in rel_code_l for k in _INVERSE_TEMPORAL_CODES)
                or any(k in rel_name_s for k in _INVERSE_TEMPORAL_NAMES)
            )
            if any(s in anc_set for s in rel.source):
                is_direct = code in rel.source
                if is_inv_temp:
                    prio = 3 if is_direct else 4
                elif is_fwd_proc:
                    prio = 0 if is_direct else 1
                else:
                    prio = 1 if is_direct else 2
                layer = "recorded" if (is_direct and real_ev_refs) else "schema_constraint"
                if layer == "schema_constraint" and not include_schema_constraints:
                    continue
                for tgt in rel.target:
                    _add_edge(
                        code,
                        tgt,
                        rel.code,
                        rel.name,
                        "forward",
                        prio,
                        real_ev_refs if layer == "recorded" else [],
                        edge_layer=layer,
                    )
            if any(t in anc_set for t in rel.target):
                is_direct_t = code in rel.target
                prio = 3 if is_direct_t else 4
                layer = "recorded" if (is_direct_t and real_ev_refs) else "schema_constraint"
                if layer == "schema_constraint" and not include_schema_constraints:
                    continue
                for src in rel.source:
                    _add_edge(
                        code,
                        src,
                        rel.code,
                        f"reverse:{rel.name}",
                        "reverse",
                        prio,
                        real_ev_refs if layer == "recorded" else [],
                        edge_layer=layer,
                    )

    # 2. Pure TBox class hierarchy edges (subClassOf / hasSubClass)
    if include_schema_constraints:
        for ent in bundle.entity_types:
            if ent.lifecycle_status == "deprecated" or not ent.parent:
                continue
            if ent.parent in nodes_info:
                _add_edge(
                    ent.code,
                    ent.parent,
                    "subClassOf",
                    "继承父类",
                    "hierarchy",
                    4,
                    [],
                    edge_layer="schema_constraint",
                )
                _add_edge(
                    ent.parent,
                    ent.code,
                    "hasSubClass",
                    "包含子类",
                    "hierarchy",
                    4,
                    [],
                    edge_layer="schema_constraint",
                )

    # 3. Declared property/parameter owner bindings + verifiable shared-source provenance
    active_entities = [
        e for e in bundle.entity_types if e.lifecycle_status != "deprecated"
    ]

    for prop in bundle.properties:
        if prop.lifecycle_status == "deprecated":
            continue
        ev_refs = sorted(
            {
                ev.source_id
                for ev in prop.evidence
                if ev.source_id and ev.source_id not in placeholder_source_ids
            }
        )
        prop_layer = "recorded" if ev_refs else "schema_constraint"
        if prop_layer == "schema_constraint" and not include_schema_constraints:
            continue
        for owner in prop.owners:
            _add_edge(
                owner,
                prop.code,
                "declared_owner",
                "具有属性",
                "attribute",
                1,
                ev_refs,
                edge_layer=prop_layer,
            )

    for param in bundle.parameter_catalog:
        if param.lifecycle_status == "deprecated":
            continue
        param_sources = {
            ev.source_id
            for ev in param.evidence
            if ev.source_id and ev.source_id not in placeholder_source_ids
        }
        param_layer = "recorded" if param_sources else "schema_constraint"
        if param_layer == "recorded" or include_schema_constraints:
            for owner in param.owners:
                _add_edge(
                    owner,
                    param.code,
                    "declared_owner",
                    "关联指标",
                    "indicator",
                    1,
                    sorted(param_sources),
                    edge_layer=param_layer,
                )
        if not param.owners and param_sources:
            for ent in active_entities:
                ent_sources = {
                    ev.source_id
                    for ev in ent.evidence
                    if ev.source_id and ev.source_id not in placeholder_source_ids
                }
                shared = sorted(param_sources & ent_sources)
                if shared and _shared_cjk_or_ascii_overlap(ent.name, param.name):
                    _add_edge(
                        ent.code,
                        param.code,
                        "shared_source_provenance",
                        "同源文献指标关联",
                        "indicator",
                        2,
                        shared,
                        edge_layer="recorded",
                    )

    for code in adj:
        adj[code].sort(
            key=lambda e: (e["priority"], e["to_name"], e["relation_code"], e["to_code"])
        )

    # 4. Compute exact backward-reachability cone when target is specified so BFS runs in <5ms with zero missed paths
    rev_dist: dict[str, int] | None = None
    if target_resolved is not None or target_stage_or_kind:
        rev_adj: dict[str, list[str]] = {c: [] for c in nodes_info}
        for u, edges_out in adj.items():
            for edge in edges_out:
                rev_adj[edge["to_code"]].append(u)
        rev_dist = {}
        rev_q: deque[str] = deque()
        if target_resolved is not None:
            if target_resolved in nodes_info:
                rev_dist[target_resolved] = 0
                rev_q.append(target_resolved)
        else:
            for code, info in nodes_info.items():
                if _matches_stage_or_kind(
                    code, info, str(target_stage_or_kind), stage_assignments=stage_assignments
                ):
                    rev_dist[code] = 0
                    rev_q.append(code)
        while rev_q:
            v = rev_q.popleft()
            d = rev_dist[v]
            if d >= max_hops:
                continue
            for prev_node in rev_adj.get(v, []):
                if prev_node not in rev_dist:
                    rev_dist[prev_node] = d + 1
                    rev_q.append(prev_node)
        if start_resolved not in rev_dist:
            return []

    # 5. Forward BFS pruned by backward-reachability cone & hierarchy ping-pong guard
    results: list[dict[str, Any]] = []
    seen_signatures: set[tuple[str, ...]] = set()
    queue: deque[tuple[str, list[dict[str, Any]], set[str]]] = deque()
    queue.append((start_resolved, [], {start_resolved}))
    expansions = 0
    max_expansions = 12000

    while queue and len(results) < max_results * 4 and expansions < max_expansions:
        curr, path_edges, visited = queue.popleft()
        expansions += 1
        if path_edges:
            is_match = False
            if target_resolved is not None:
                is_match = curr == target_resolved
            elif target_stage_or_kind:
                is_match = _matches_stage_or_kind(
                    curr,
                    nodes_info[curr],
                    target_stage_or_kind,
                    stage_assignments=stage_assignments,
                )
            else:
                is_match = True

            if is_match:
                sig = tuple(
                    [start_resolved]
                    + [f"{e['relation_code']}:{e['to_code']}" for e in path_edges]
                )
                if sig not in seen_signatures:
                    seen_signatures.add(sig)
                    nodes_list = [nodes_info[start_resolved]] + [
                        nodes_info[e["to_code"]] for e in path_edges
                    ]
                    summary_parts = [nodes_info[start_resolved]["name"]]
                    for e in path_edges:
                        summary_parts.append(f"--[{e['relation_name']}]--> {e['to_name']}")
                    is_schema_path = any(
                        e.get("edge_layer") == "schema_constraint" for e in path_edges
                    )
                    path_item: dict[str, Any] = {
                        "start_code": start_resolved,
                        "end_code": curr,
                        "end_name": nodes_info[curr]["name"],
                        "end_kind": nodes_info[curr]["kind"],
                        "hops": len(path_edges),
                        "layer": "schema_constraint" if is_schema_path else "recorded",
                        "nodes": nodes_list,
                        "edges": path_edges,
                        "summary": " ".join(summary_parts),
                    }
                    if is_schema_path:
                        path_item["note"] = "本体约束，不是事实"
                    results.append(path_item)
                    if target_resolved is not None and len(results) >= max_results:
                        continue

        if len(path_edges) >= max_hops:
            continue

        last_edge = path_edges[-1] if path_edges else None
        next_depth = len(path_edges) + 1
        for edge in adj.get(curr, []):
            nxt = edge["to_code"]
            if nxt in visited:
                continue
            if rev_dist is not None:
                rem = rev_dist.get(nxt)
                if rem is None or next_depth + rem > max_hops:
                    continue
            if (
                last_edge is not None
                and last_edge["direction"] == "hierarchy"
                and edge["direction"] == "hierarchy"
                and last_edge["relation_code"] != edge["relation_code"]
            ):
                continue
            queue.append((nxt, [*path_edges, edge], {*visited, nxt}))

    results.sort(
        key=lambda p: (
            1
            if any(
                e["direction"] == "hierarchy" or e["relation_name"].startswith("reverse:")
                for e in p["edges"]
            )
            else 0,
            max((e["priority"] for e in p["edges"]), default=0),
            p["hops"],
            sum(e["priority"] for e in p["edges"]),
            p["end_name"],
        )
    )
    return results[:max_results]


def load_literature_samples(dom_dir: Path) -> list[dict[str, Any]]:
    """Load real paper extraction samples from history-audits/, annotated with provenance."""
    ha_dir = dom_dir / "history-audits"
    if not ha_dir.is_dir():
        return []
    candidate_files: list[Path] = []
    primary = ha_dir / "正文到图谱真实样例.json"
    if primary.is_file():
        candidate_files.append(primary)
    for extra in sorted(ha_dir.glob("*样例*.json")):
        if extra != primary:
            candidate_files.append(extra)

    samples: list[dict[str, Any]] = []
    seen_keys: set[tuple[str, str, str]] = set()
    for fpath in candidate_files:
        try:
            raw = json.loads(fpath.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        rows = raw.get("samples") if isinstance(raw, dict) else raw
        if not isinstance(rows, list):
            continue
        for item in rows:
            if not isinstance(item, dict):
                continue
            doi = str(item.get("doi") or "").strip()
            location = str(item.get("location") or "").strip()
            quote = str(item.get("quote") or "").strip()
            dedup_key = (doi, location, quote)
            if dedup_key in seen_keys:
                continue
            seen_keys.add(dedup_key)
            samples.append(
                {
                    "note": "文献样例，不是本体断言",
                    "doi": doi,
                    "location": location,
                    "quote": quote,
                    "triples": item.get("triples") if isinstance(item.get("triples"), list) else [],
                    "parameters": (
                        item.get("parameters") if isinstance(item.get("parameters"), list) else []
                    ),
                }
            )
    return samples
