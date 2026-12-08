"""Deterministic FTS5 + substring TBox search and inheritance-aware multi-hop path explorer."""

from __future__ import annotations

import re
import sqlite3
from collections import deque
from pathlib import Path
from typing import Any

from workbench.meta_schema.models import BaseOntologyTerm, OntologyBundle, TermKind

_TOKEN_RE = re.compile(r"[A-Za-z0-9_./-]+|[\u4e00-\u9fff]+")

_TEST_ACTIVITY_KEYWORDS = (
    "检测",
    "测试",
    "表征",
    "分析",
    "观察",
    "光谱",
    "衍射",
    "电镜",
    "充放电",
    "characterisation",
    "inspection",
)

_STEM_GROUPS: tuple[tuple[str, ...], ...] = (
    ("粒度", "粒径", "d50", "d10", "d90", "激光"),
    ("比表面积", "bet"),
    ("水分", "干燥", "含水"),
    ("振实密度", "压实密度", "密度"),
    ("拉曼", "raman", "d峰", "g峰", "id/ig"),
    ("充放电", "容量", "倍率", "电化学", "循环"),
    ("碳包覆", "碳含量", "包覆层", "tem", "透射电镜"),
    ("xrd", "物相", "晶相", "衍射"),
    ("磁性异物", "杂质", "icp", "质量分数"),
    ("黏度", "粘度", "固含量", "流变", "浆料"),
    ("砂磨", "研磨", "进料", "转速", "温度", "时间"),
)


def _iter_terms(bundle: OntologyBundle) -> list[tuple[TermKind, BaseOntologyTerm]]:
    items: list[tuple[TermKind, BaseOntologyTerm]] = []
    items.extend(("entity", e) for e in bundle.entity_types)
    items.extend(("relation", r) for r in bundle.relation_types)
    items.extend(("attribute", p) for p in bundle.properties)
    items.extend(("parameter", p) for p in bundle.parameter_catalog)
    return items


def _resolve_evidence_list(
    term: BaseOntologyTerm, source_doi_by_id: dict[str, str]
) -> list[dict[str, Any]]:
    resolved: list[dict[str, Any]] = []
    for ev in term.evidence:
        doi = ev.doi or source_doi_by_id.get(ev.source_id)
        resolved.append(
            {
                "source_id": ev.source_id,
                "location": ev.location,
                "quote": ev.quote,
                "doi": doi,
            }
        )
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


def _fts5_trigram_query(
    sqlite_path: Path, domain_id: str, query_text: str, limit: int
) -> list[str]:
    """Safely query SQLite FTS5 trigram index using double-quoted phrases."""
    if not sqlite_path.exists():
        return []
    tokens = [t.strip() for t in query_text.split() if len(t.strip()) >= 3]
    if not tokens:
        if len(query_text.strip()) >= 3:
            tokens = [query_text.strip()]
        else:
            return []
    match_expr = " AND ".join('"' + tok.replace('"', '""') + '"' for tok in tokens)
    try:
        conn = sqlite3.connect(f"file:{sqlite_path}?mode=ro", uri=True, timeout=10.0)
    except sqlite3.Error:
        try:
            conn = sqlite3.connect(str(sqlite_path), timeout=10.0)
        except sqlite3.Error:
            return []

    try:
        rows = conn.execute(
            """
            SELECT code
            FROM fts_terms
            WHERE domain_id = ? AND fts_terms MATCH ?
            ORDER BY bm25(fts_terms)
            LIMIT ?
            """,
            (domain_id, match_expr, limit),
        ).fetchall()
        return [str(r[0]) for r in rows]
    except sqlite3.Error:
        return []
    finally:
        conn.close()


def search_tbox(
    sqlite_path: Path | None,
    bundle: OntologyBundle,
    query: str,
    limit: int = 30,
) -> list[dict[str, Any]]:
    """Search TBox terms using FTS5 trigram (>=3 chars) plus case-insensitive substring fallback."""
    q = (query or "").strip()
    if not q:
        return []

    source_doi_by_id = {s.id: s.doi for s in bundle.sources if s.doi}
    source_name_by_id = {s.id: s.name for s in bundle.sources}
    term_lookup: dict[str, tuple[TermKind, BaseOntologyTerm]] = {
        term.code: (kind, term) for kind, term in _iter_terms(bundle)
    }

    hits_by_code: dict[str, dict[str, Any]] = {}

    # 1. Try SQLite FTS5 trigram when query contains >= 3-char segment
    if sqlite_path is not None and len(q) >= 3:
        fts_codes = _fts5_trigram_query(sqlite_path, bundle.domain_id, q, limit)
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

    # 2. Substring fallback & ranking boost (essential for 1-2 char CJK terms like '砂磨', '水分')
    q_lower = q.lower()
    raw_parts = [p.lower() for p in _TOKEN_RE.findall(q) if len(p) >= 2]
    search_needles = [q_lower]
    for p in raw_parts:
        if p not in search_needles:
            search_needles.append(p)

    for kind, term in _iter_terms(bundle):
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

        # If full phrase didn't match directly, check sub-tokens only when multiple tokens exist
        if not matched_fields and len(search_needles) > 1:
            token_hits = 0
            for tok in search_needles[1:]:
                if tok in name_l or tok in code_l or tok in ev_blob or tok in def_l:
                    token_hits += 1
            if token_hits > 0:
                matched_fields.append("tokens")
                score += 20.0 * token_hits

        if matched_fields:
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


def _resolve_node_code(bundle: OntologyBundle, query: str) -> str | None:
    q = (query or "").strip()
    if not q:
        return None
    for _, term in _iter_terms(bundle):
        if term.code == q:
            return term.code
    q_low = q.lower()
    for _, term in _iter_terms(bundle):
        if term.name.lower() == q_low:
            return term.code
    for _, term in _iter_terms(bundle):
        if q_low in term.name.lower():
            return term.code
    return None


def _matches_stage_or_kind(
    node_code: str,
    node_info: dict[str, Any],
    target_stage_or_kind: str,
) -> bool:
    t = target_stage_or_kind.strip().lower()
    kind = str(node_info.get("kind", "")).lower()
    name = str(node_info.get("name", "")).lower()
    module = str(node_info.get("module") or "").lower()

    if t in {"parameter", "indicator", "指标", "参数"}:
        return kind == "parameter"
    if t in {"entity", "relation", "attribute"}:
        return kind == t
    if t == "characterize":
        return kind == "parameter" or module in {"检测", "指标", "参数计量", "量值与测量"} or any(
            kw in name for kw in ("检测", "指标", "样品", "表征")
        )
    if t == "process":
        return module in {"工序", "设备", "工艺执行", "工艺设备"} or any(
            kw in name for kw in ("工序", "工艺", "设备", "烧结", "砂磨", "干燥", "轧制")
        )
    if t == "recipe":
        return module in {"材料", "实验与计算", "工艺物料"} or any(
            kw in name for kw in ("原料", "配方", "配料", "前驱体", "浆料")
        )
    if t == "quality":
        return module in {"质量", "质量与评级", "检验验收"} or any(
            kw in name for kw in ("质量", "合格", "不合格", "放行", "偏差", "检验")
        )
    return t in name or t == node_code.lower()


def find_relation_paths(
    bundle: OntologyBundle,
    start_code: str,
    target_code: str | None = None,
    target_stage_or_kind: str | None = None,
    max_hops: int = 5,
    max_results: int = 12,
) -> list[dict[str, Any]]:
    """Inheritance-aware BFS walking forward/reverse relations and deterministic indicator_binding edges."""
    start_resolved = _resolve_node_code(bundle, start_code)
    if not start_resolved:
        return []
    target_resolved = _resolve_node_code(bundle, target_code) if target_code else None

    nodes_info: dict[str, dict[str, Any]] = {}
    for kind, term in _iter_terms(bundle):
        if term.lifecycle_status == "deprecated":
            continue
        nodes_info[term.code] = {
            "code": term.code,
            "name": term.name,
            "kind": kind,
            "module": term.module,
        }
    if start_resolved not in nodes_info:
        return []

    # Build entity ancestor closure (cycle-safe)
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

    # Build adjacency list: node_code -> list of edge dicts
    adj: dict[str, list[dict[str, Any]]] = {c: [] for c in nodes_info}

    def _add_edge(
        u: str,
        v: str,
        rel_code: str,
        rel_name: str,
        direction: str,
        priority: int,
        evidence_refs: list[str],
    ) -> None:
        if u not in nodes_info or v not in nodes_info or u == v:
            return
        adj[u].append(
            {
                "from_code": u,
                "from_name": nodes_info[u]["name"],
                "to_code": v,
                "to_name": nodes_info[v]["name"],
                "relation_code": rel_code,
                "relation_name": rel_name,
                "direction": direction,
                "priority": priority,
                "evidence_refs": evidence_refs,
            }
        )

    # 1. Relation endpoints (inheritance-aware for entities)
    active_relations = [
        r for r in bundle.relation_types if r.lifecycle_status != "deprecated"
    ]
    for code, info in nodes_info.items():
        if info["kind"] != "entity":
            continue
        anc_set = set(ancestors.get(code, [code]))
        for rel in active_relations:
            ev_refs = [ev.source_id for ev in rel.evidence if ev.source_id]
            # Forward: source matches code or ancestor of code
            if any(s in anc_set for s in rel.source):
                # Prefer direct match priority 1 over inherited priority 2
                prio = 1 if code in rel.source else 2
                for tgt in rel.target:
                    _add_edge(code, tgt, rel.code, rel.name, "forward", prio, ev_refs)
            # Reverse: target matches code or ancestor of code
            if any(t in anc_set for t in rel.target):
                prio = 2 if code in rel.target else 3
                for src in rel.source:
                    _add_edge(
                        code,
                        src,
                        rel.code,
                        f"reverse:{rel.name}",
                        "reverse",
                        prio,
                        ev_refs,
                    )

    # 2. Deterministic indicator_binding edges linking 检测活动 / 检测结果 / owners -> parameter_catalog
    test_entities = [
        e
        for e in bundle.entity_types
        if e.lifecycle_status != "deprecated"
        and (
            e.code in {"E43b6c32fad", "E1554a82299", "CharacterisationExecution"}
            or any(kw in e.name.lower() for kw in _TEST_ACTIVITY_KEYWORDS)
            or "检测结果" in e.name
        )
    ]
    result_entity_codes = [
        e.code
        for e in test_entities
        if "检测结果" in e.name or e.code == "E1554a82299"
    ]

    for param in bundle.parameter_catalog:
        if param.lifecycle_status == "deprecated":
            continue
        param_sources = {ev.source_id for ev in param.evidence if ev.source_id}
        param_text = f"{param.code} {param.name} {param.definition}".lower()

        # Explicit owners
        for owner in param.owners:
            _add_edge(
                owner,
                param.code,
                "indicator_binding",
                "indicator_binding",
                "indicator",
                1,
                sorted(param_sources),
            )

        # Shared evidence source_id or stem matching with test/result entities
        matched_specific = False
        for ent in test_entities:
            ent_sources = {ev.source_id for ev in ent.evidence if ev.source_id}
            shared = sorted(param_sources & ent_sources)
            ent_text = f"{ent.code} {ent.name} {ent.definition}".lower()
            stem_hit = any(
                any(s in ent_text for s in grp) and any(s in param_text for s in grp)
                for grp in _STEM_GROUPS
            )
            if shared or stem_hit:
                matched_specific = True
                _add_edge(
                    ent.code,
                    param.code,
                    "indicator_binding",
                    "indicator_binding",
                    "indicator",
                    1 if shared else 2,
                    shared or sorted(param_sources),
                )

        # Connect generic 检测结果 node(s) so walk to 指标 works even when parameter lacks owners
        for rcode in result_entity_codes:
            _add_edge(
                rcode,
                param.code,
                "indicator_binding",
                "indicator_binding",
                "indicator",
                3 if matched_specific else 2,
                sorted(param_sources),
            )

    # Sort outgoing edges deterministically by priority then target name
    for code in adj:
        adj[code].sort(
            key=lambda e: (e["priority"], e["to_name"], e["relation_code"], e["to_code"])
        )

    # 3. BFS
    results: list[dict[str, Any]] = []
    seen_signatures: set[tuple[str, ...]] = set()
    queue: deque[tuple[str, list[dict[str, Any]], set[str]]] = deque()
    queue.append((start_resolved, [], {start_resolved}))

    while queue and len(results) < max_results * 3:
        curr, path_edges, visited = queue.popleft()
        if path_edges:
            is_match = False
            if target_resolved is not None:
                is_match = curr == target_resolved
            elif target_stage_or_kind:
                is_match = _matches_stage_or_kind(
                    curr, nodes_info[curr], target_stage_or_kind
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
                    results.append(
                        {
                            "start_code": start_resolved,
                            "end_code": curr,
                            "end_name": nodes_info[curr]["name"],
                            "end_kind": nodes_info[curr]["kind"],
                            "hops": len(path_edges),
                            "nodes": nodes_list,
                            "edges": path_edges,
                            "summary": " ".join(summary_parts),
                        }
                    )
                    if target_resolved is not None and len(results) >= max_results:
                        continue

        if len(path_edges) >= max_hops:
            continue

        for edge in adj.get(curr, []):
            nxt = edge["to_code"]
            if nxt in visited:
                continue
            queue.append((nxt, [*path_edges, edge], {*visited, nxt}))

    # Rank: prefer shortest hops, then lower total edge priority, then parameter endpoints when exploring
    results.sort(
        key=lambda p: (
            p["hops"],
            sum(e["priority"] for e in p["edges"]),
            p["end_name"],
        )
    )
    return results[:max_results]
