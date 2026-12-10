"""Explicit FreeHand Function Calling tool (`ontology_graph`) for in-process, scope-locked TBox exploration."""

from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path
from typing import Any, Callable

from workbench.meta_schema.evidence_mappers import apply_evidence_annotations_to_bundle
from workbench.meta_schema.models import (
    BaseOntologyTerm,
    MaturityCell,
    OntologyBundle,
    StageMappingSpec,
    TermKind,
)
from workbench.meta_schema.stage_gaps import (
    build_entity_ancestor_chains,
    extract_factual_gaps,
    read_gap_states_readonly as _read_gap_states_readonly,
    resolve_term_stages,
)
from workbench.qa_engine.freehand_runtime import agent as fh_agent
from workbench.qa_engine.graph_explorer import (
    _iter_terms,
    _resolve_evidence_list,
    _shared_cjk_or_ascii_overlap,
    clean_source_note,
    find_relation_paths,
    is_placeholder_source,
    load_literature_samples,
    resolve_term_code,
    search_tbox,
)
from workbench.qa_engine.literature_reader import (
    LiteratureAccessDeniedError,
    LiteratureNotFoundError,
    read_included_paper,
    search_included_literature,
)
from workbench.qa_engine.offline_bash import format_allowed_scopes_summary

GRAPH_TOOL_NAME = "ontology_graph"

_BUNDLE_MEM_CACHE: dict[tuple[str, int, int], OntologyBundle] = {}

_ACTION_LABELS_ZH: dict[str, str] = {
    "overview": "查看已锁定本体图谱概览",
    "search": "检索本体受控词项",
    "inspect": "核查词项定义、继承关系与同源邻域",
    "paths": "走查多跳关联与模式约束路径",
    "relations": "查看关系签名与结构约束",
    "samples": "检索文献正文到图谱抽取样例",
    "gaps": "查看成熟度与待补缺口",
    "rules": "读取领域抽取规则",
    "papers": "检索正式计入论文清单与全文段落",
    "paper": "精读单篇论文目录与原文段落",
}


def ontology_graph_tool_spec() -> dict[str, Any]:
    """Return FreeHand-compatible tool specification for explicit ontology graph queries."""
    query_item_props: dict[str, Any] = {
        "action": {
            "type": "string",
            "enum": [
                "overview",
                "search",
                "inspect",
                "paths",
                "relations",
                "samples",
                "gaps",
                "rules",
                "papers",
                "paper",
            ],
            "description": (
                "overview: list locked scopes, counts, modules, maturity; "
                "search: FTS5 + scored term search across 1 or all locked scopes; "
                "inspect: rich neighborhood for 1..N terms (ancestors, subclasses, siblings, "
                "relations, properties, related domain concepts/parameters, quotes/DOIs, paper extractions); "
                "paths: multi-hop relation paths from start to optional target/stage; "
                "relations: list relation types (source -> target); "
                "samples: paper text-to-graph extraction samples; "
                "gaps: maturity & factual gap candidates; "
                "rules: read domain-rules.txt; "
                "papers: list/search included literature manifests & parsed/*.md fulltext by query/term/source_id/doi; "
                "paper: read TOC or verbatim paragraphs of an included paper by source_id + section/paragraphs/page/location."
            ),
        },
        "domain": {
            "type": "string",
            "description": "Target domain_id within locked scopes (optional; defaults to all locked scopes).",
        },
        "version": {
            "type": "string",
            "description": "Target release version within locked scopes (optional; defaults to session-locked version).",
        },
        "query": {
            "type": "string",
            "description": "Keyword filter for search, relations, samples, gaps, or rules.",
        },
        "kind": {
            "type": "string",
            "enum": ["entity", "relation", "attribute", "parameter"],
            "description": "Optional term kind filter for search.",
        },
        "term": {
            "type": "string",
            "description": "Single concept code or name for inspect.",
        },
        "terms": {
            "type": "array",
            "items": {"type": "string"},
            "description": "Batch list of concept codes or names to inspect in one call (up to 12).",
        },
        "start": {
            "type": "string",
            "description": "Start concept code or name for paths.",
        },
        "target": {
            "type": "string",
            "description": "Optional target concept code or name for paths.",
        },
        "stage": {
            "type": "string",
            "description": "Optional stage filter (recipe | process | characterize | quality) or target kind for paths/gaps.",
        },
        "max_hops": {
            "type": "integer",
            "description": "Maximum path hops (1..8, default 5).",
        },
        "include_schema": {
            "type": "boolean",
            "description": "Include class-hierarchy & domain/range schema constraint paths alongside recorded paths.",
        },
        "limit": {
            "type": "integer",
            "description": "Max items returned (default 12).",
        },
        "full": {
            "type": "boolean",
            "description": "Return untruncated quotes, definitions, and full lists.",
        },
        "include_modeling": {
            "type": "boolean",
            "description": "Set true ONLY when the user explicitly asks about ontology schema design, TBox/ABox modeling rules, owners, or audit status.",
        },
        "source_id": {
            "type": "string",
            "description": "Included paper source_id (or code_number/alias) for `paper` or `papers`.",
        },
        "doi": {
            "type": "string",
            "description": "Optional DOI filter for `papers`.",
        },
        "toc": {
            "type": "boolean",
            "description": "For `paper`: return only metadata and section/page TOC.",
        },
        "section": {
            "type": "string",
            "description": "For `paper`: filter by section title substring.",
        },
        "paragraphs": {
            "type": "string",
            "description": "For `paper`: paragraph range (e.g. '¶1-¶5' or '3').",
        },
        "page": {
            "type": "string",
            "description": "For `paper`: physical PDF page or range (e.g. '4' or '4-6').",
        },
        "location": {
            "type": "string",
            "description": "For `paper`: target anchor location (e.g. 'Results ¶1' or '物理第4页 ¶2').",
        },
        "quote": {
            "type": "string",
            "description": "For `paper`: locate block containing verbatim quote substring.",
        },
        "window": {
            "type": "integer",
            "description": "For `paper`: context paragraph window around target location (default 1).",
        },
    }

    return {
        "type": "function",
        "name": GRAPH_TOOL_NAME,
        "description": (
            "Query session-locked Ontology Workbench graphs directly in memory (<5ms, read-only, inheritance-aware). "
            "Prefer this over spawning bash CLI subprocesses for ontology lookup, neighborhood inspection, multi-hop paths, "
            "relation types, paper samples, maturity/gaps, and domain rules. Supports single action or `queries` batching. "
            "Full JSON output is persisted to log/outputs/ in your session workspace."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "description": {
                    "type": "string",
                    "description": (
                        "Required: concise active-voice summary of what this graph lookup checks, "
                        "in the user's language (5-15 words, no raw flags)."
                    ),
                },
                **query_item_props,
                "queries": {
                    "type": "array",
                    "description": "Optional batch of graph sub-queries executed together in a single turn (up to 10).",
                    "items": {
                        "type": "object",
                        "properties": query_item_props,
                        "required": ["action"],
                        "additionalProperties": False,
                    },
                },
            },
            "required": ["description"],
            "additionalProperties": False,
        },
    }


def format_graph_call_summary(args: dict[str, Any]) -> str:
    """Format a compact one-line signature for SSE tool_start/tool_end command display."""
    queries = args.get("queries")
    if isinstance(queries, list) and queries:
        parts: list[str] = []
        for q in queries[:4]:
            if not isinstance(q, dict):
                continue
            act = str(q.get("action") or "query")
            focus = (
                q.get("source_id")
                or q.get("term")
                or (",".join(str(x) for x in q["terms"][:3]) if isinstance(q.get("terms"), list) else None)
                or q.get("query")
                or q.get("start")
                or q.get("domain")
                or ""
            )
            parts.append(f"{act}({focus})" if focus else act)
        more = f" +{len(queries) - 4}" if len(queries) > 4 else ""
        return f"ontology_graph batch[{len(queries)}]: " + "; ".join(parts) + more

    act = str(args.get("action") or "overview")
    kv: list[str] = []
    for key in ("domain", "version", "source_id", "section", "paragraphs", "page", "location", "term", "query", "start", "target", "stage", "kind"):
        raw = args.get(key)
        if isinstance(raw, str) and raw.strip():
            kv.append(f"{key}={raw.strip()}")
    if isinstance(args.get("terms"), list) and args["terms"]:
        joined = ",".join(str(x) for x in args["terms"][:5])
        if len(args["terms"]) > 5:
            joined += ",…"
        kv.append(f"terms=[{joined}]")
    return f"ontology_graph {act}" + (f" ({', '.join(kv)})" if kv else "")


def synthesize_graph_description(args: dict[str, Any]) -> str:
    """Return explicit `description` or synthesize a concise Chinese summary when omitted by the model."""
    explicit = str(args.get("description") or "").strip()
    if explicit:
        return explicit
    queries = args.get("queries")
    if isinstance(queries, list) and queries:
        acts = [
            str(q.get("action") or "query")
            for q in queries[:4]
            if isinstance(q, dict)
        ]
        return f"批量执行 {len(queries)} 项图谱查询（{', '.join(acts)}）"
    act = str(args.get("action") or "overview").strip().lower()
    base = _ACTION_LABELS_ZH.get(act, f"执行图谱查询 {act}")
    focus = (
        str(args.get("source_id") or "").strip()
        or str(args.get("term") or "").strip()
        or (
            "、".join(str(x) for x in args["terms"][:3])
            if isinstance(args.get("terms"), list) and args["terms"]
            else ""
        )
        or str(args.get("query") or "").strip()
        or (
            f"{args.get('start')} → {args.get('target')}"
            if args.get("start") and args.get("target")
            else str(args.get("start") or "").strip()
        )
    )
    return f"{base}：{focus}" if focus else base


def _clip(text: str, max_len: int, full: bool) -> str:
    s = (text or "").strip()
    if full or max_len <= 0 or len(s) <= max_len:
        return s
    return s[:max_len] + "…"


def _code_label(code: str, name_by_code: dict[str, str]) -> str:
    label = name_by_code.get(code)
    return f"{code}({label})" if label else code


def _format_ref_short(evs: list[dict[str, Any]], clean_note: str) -> str:
    if evs:
        ev0 = evs[0]
        if ev0.get("doi") and ev0.get("source_id"):
            return f"{ev0['source_id']}/{ev0['doi']}"
        return str(ev0.get("source_id") or ev0.get("doi") or clean_note or "")
    return clean_note


def _load_cached_bundle(data_dir: Path, domain_id: str, version: str | None) -> OntologyBundle:
    ddir = data_dir / "domains" / domain_id
    if not ddir.is_dir():
        raise FileNotFoundError(f"Domain not found: {domain_id}")
    ver = (version or "").strip()
    if not ver:
        dmeta = ddir / "domain.json"
        if dmeta.is_file():
            ver = str(json.loads(dmeta.read_text(encoding="utf-8")).get("head_version") or "").strip()
    if not ver:
        raise FileNotFoundError(f"No head_version found for domain: {domain_id}")
    bpath = (ddir / "releases" / ver / "bundle.json").resolve()
    if not bpath.is_file():
        raise FileNotFoundError(f"Release bundle not found: {domain_id}@{ver}")
    apath = ddir / "evidence-annotations" / f"{ver}.json"
    b_mtime_ns = bpath.stat().st_mtime_ns
    a_mtime_ns = apath.stat().st_mtime_ns if apath.is_file() else 0
    cache_key = (str(bpath), b_mtime_ns, a_mtime_ns)
    cached = _BUNDLE_MEM_CACHE.get(cache_key)
    if cached is not None:
        return cached
    if len(_BUNDLE_MEM_CACHE) > 32:
        _BUNDLE_MEM_CACHE.clear()
    loaded = OntologyBundle.model_validate_json(bpath.read_text(encoding="utf-8"))
    annotations: dict[str, Any] | None = None
    if apath.is_file():
        annotations = json.loads(apath.read_text(encoding="utf-8"))
    if annotations is not None or any(
        ev.source_id == "S0"
        for coll in (
            loaded.entity_types,
            loaded.relation_types,
            loaded.properties,
            loaded.parameter_catalog,
        )
        for t in coll
        for ev in t.evidence
    ):
        loaded = apply_evidence_annotations_to_bundle(loaded, annotations)
    _BUNDLE_MEM_CACHE[cache_key] = loaded
    return loaded


def _read_domain_display_name(data_dir: Path, domain_id: str, fallback: str = "") -> str:
    dmeta = data_dir / "domains" / domain_id / "domain.json"
    if dmeta.is_file():
        try:
            raw = json.loads(dmeta.read_text(encoding="utf-8"))
            name = str(raw.get("display_name") or "").strip()
            if name:
                return name
        except Exception:
            pass
    return fallback or domain_id


def _read_stage_spec(data_dir: Path, domain_id: str) -> StageMappingSpec:
    spath = data_dir / "domains" / domain_id / "stage-mapping.json"
    if spath.is_file():
        try:
            return StageMappingSpec.model_validate_json(spath.read_text(encoding="utf-8"))
        except Exception:
            pass
    return StageMappingSpec(domain_id=domain_id)


def _read_stage_assignments(
    data_dir: Path, domain_id: str, bundle: OntologyBundle
) -> dict[str, list[str]]:
    spec = _read_stage_spec(data_dir, domain_id)
    resolved = resolve_term_stages(bundle, spec)
    raw_map = resolved.get("term_stages") or {}
    return {k: [str(st) for st in v] for k, v in raw_map.items()}


def _read_maturity_summary(
    data_dir: Path,
    domain_id: str,
    *,
    full: bool = False,
    include_modeling: bool = False,
) -> dict[str, Any]:
    mpath = data_dir / "domains" / domain_id / "maturity.json"
    if not mpath.is_file():
        return {}
    try:
        raw = json.loads(mpath.read_text(encoding="utf-8"))
    except Exception:
        return {}
    cells_raw = (
        raw.get("cells")
        if isinstance(raw, dict) and isinstance(raw.get("cells"), dict)
        else raw
    )
    if not isinstance(cells_raw, dict):
        return {}
    out: dict[str, Any] = {}
    for st, item in cells_raw.items():
        if not isinstance(item, dict):
            continue
        try:
            cell = MaturityCell.model_validate(item)
            if full and include_modeling:
                out[st] = cell.model_dump(mode="json")
            elif include_modeling:
                out[st] = {"level": cell.level, "source_kind": cell.source_kind}
            else:
                out[st] = {"level": cell.level}
        except Exception:
            out[st] = {"level": item.get("level")}
    return out


class OntologyGraphExecutor:
    """In-process executor for `ontology_graph` strictly confined to session-locked scopes."""

    def __init__(
        self,
        *,
        data_dir: Path,
        allowed_scopes: list[dict[str, str]] | None = None,
    ) -> None:
        self.data_dir = data_dir.resolve()
        self.sqlite_path = self.data_dir / ".workbench" / "state.sqlite3"
        self.scope_enforced = allowed_scopes is not None
        norm: list[tuple[str, str]] = []
        for sc in allowed_scopes or []:
            did = str(sc.get("domain_id") or "").strip()
            ver = str(sc.get("version") or "").strip()
            if did and (did, ver) not in norm:
                norm.append((did, ver))
        self.allowed_pairs = norm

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
        if explicit_versions and req_ver not in explicit_versions:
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
            bundle = _load_cached_bundle(self.data_dir, did, ver)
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
                    "display_name": _read_domain_display_name(
                        self.data_dir, did, bundle.domain_name
                    ),
                    "version": bundle.version,
                    "counts": counts_obj,
                    "modules": dict(
                        sorted(mod_counts.items(), key=lambda kv: (-kv[1], kv[0]))
                    ),
                    "maturity": _read_maturity_summary(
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
            bundle = _load_cached_bundle(self.data_dir, did, ver)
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
                                    else _clip(str(ev.get("quote") or ""), 160, False)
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
                    "definition": _clip(str(h.get("definition") or ""), 140, full),
                }
                if h.get("module"):
                    row["module"] = h["module"]
                if h.get("units"):
                    row["units"] = h["units"]
                if h.get("datatype"):
                    row["datatype"] = h["datatype"]
                if include_modeling and owners_raw is not None:
                    row["owners"] = [_code_label(c, name_by_code) for c in owners_raw]
                clean_note = clean_source_note(h.get("source_note"), placeholder_ids)
                if clean_note:
                    row["source_note"] = _clip(clean_note, 90, full)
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
        code = resolve_term_code(bundle, raw_term_query, sx)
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
                    sib_ref = _format_ref_short(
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
                "source": [_code_label(c, name_by_code) for c in r.source],
                "target": [_code_label(c, name_by_code) for c in r.target],
            }
            if r.definition:
                rel_obj["definition"] = _clip(r.definition, 120, full)
            if via_code and via_code != code:
                rel_obj["via"] = _code_label(via_code, name_by_code)
            if real_rel_evs:
                rel_obj["ref"] = _format_ref_short(real_rel_evs, "")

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
                                "bridge_class": _code_label(bridge_cls, name_by_code),
                                "bridge_definition": _clip(bridge_term.definition, 100, full),
                                "relation_code": r.code,
                                "relation_name": r.name,
                                "relation_definition": _clip(r.definition, 100, full),
                                "source": [_code_label(c, name_by_code) for c in r.source],
                                "target": [_code_label(c, name_by_code) for c in r.target],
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
                    p_item["via"] = _code_label(via_code, name_by_code)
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
                    pm_item["via"] = _code_label(via_code, name_by_code)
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
                    else _clip(str(ev.get("quote") or ""), 280, full)
                ),
                "quote_kind": ev_kind,
            }
            if ev.get("modeling_reason"):
                ev_entry["modeling_reason"] = _clip(str(ev["modeling_reason"]), 180, full)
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
                "definition": _clip(r_term.definition, 140, full),
            }
            if r_kind == "parameter":
                n_obj["units"] = list(getattr(r_term, "units", []) or [])
            elif r_kind == "attribute":
                n_obj["datatype"] = getattr(r_term, "datatype", "")
            if include_modeling and r_kind in ("parameter", "attribute"):
                r_owners = getattr(r_term, "owners", []) or []
                n_obj["owners"] = [_code_label(c, name_by_code) for c in r_owners]
            if r_evs:
                ev0 = r_evs[0]
                n_obj["ref"] = _format_ref_short(r_evs, r_clean_note)
                if ev0.get("location"):
                    n_obj["location"] = ev0["location"]
                if ev0.get("quote"):
                    ev0_kind = ev0.get("quote_kind") or "verbatim_quote"
                    n_obj["quote"] = (
                        str(ev0["quote"])
                        if ev0_kind == "verbatim_quote"
                        else _clip(str(ev0["quote"]), 200, full)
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
            "definition": _clip(term.definition, 320, full),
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
                _code_label(c, name_by_code) for c in getattr(term, "source", [])
            ]
            result["target_endpoints"] = [
                _code_label(c, name_by_code) for c in getattr(term, "target", [])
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
                    "quote": s["quote"] if full else _clip(s["quote"], 220, False),
                }
                for s in matching_samples
            ]

        if include_modeling:
            result["stages"] = stage_map.get(term.code, [])
            result["adoption_status"] = term.adoption_status or term.audit_status
            result["audit_status"] = term.audit_status
            if term.why_needed:
                result["why_needed"] = _clip(term.why_needed, 200, full)
            result["inherited_schema_relations"] = schema_rels if full else schema_rels[:14]
            if kind == "entity" and bridged_rels:
                result["bridged_execution_relations"] = bridged_rels
            if kind in ("attribute", "parameter"):
                owners_list = getattr(term, "owners", []) or []
                result["owners"] = [_code_label(c, name_by_code) for c in owners_list]
        return result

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
                bundle = _load_cached_bundle(self.data_dir, did, ver)
                dom_dir = self.data_dir / "domains" / did
                stage_map = (
                    _read_stage_assignments(self.data_dir, did, bundle)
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
            bundle = _load_cached_bundle(self.data_dir, did, ver)
            dom_dir = self.data_dir / "domains" / did
            stage_map = _read_stage_assignments(self.data_dir, did, bundle)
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
                                "source": [_code_label(c, name_by_code) for c in r.source],
                                "target": [_code_label(c, name_by_code) for c in r.target],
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
            bundle = _load_cached_bundle(self.data_dir, did, ver)
            placeholder_ids = {s.id for s in bundle.sources if is_placeholder_source(s)}
            source_doi_by_id = {s.id: s.doi for s in bundle.sources if s.doi}
            name_by_code = {
                t.code: t.name for _, t in _iter_terms(bundle, include_deprecated=False)
            }

            rel_rows: list[dict[str, Any]] = []
            for r in bundle.relation_types:
                if r.lifecycle_status == "deprecated":
                    continue
                src_labels = [_code_label(c, name_by_code) for c in r.source]
                tgt_labels = [_code_label(c, name_by_code) for c in r.target]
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
                    "definition": _clip(r.definition, 140, full),
                    "source": src_labels,
                    "target": tgt_labels,
                }
                if real_evs:
                    item["ref"] = _format_ref_short(real_evs, "")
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
                            "ref": _format_ref_short(
                                p_evs, clean_source_note(p.source_note, placeholder_ids)
                            ),
                        }
                    )
                scope_payload["unowned_parameters_count"] = len(unowned_params)
                scope_payload["unowned_parameters"] = (
                    unowned_params if full else unowned_params[:20]
                )
            scope_rows.append(scope_payload)

        if len(scope_rows) == 1:
            return {"ok": True, "action": "relations", **scope_rows[0]}
        return {"ok": True, "action": "relations", "scopes": scope_rows}

    def _exec_samples(self, q: dict[str, Any]) -> dict[str, Any]:
        kw = str(q.get("query") or q.get("term") or "").strip().lower()
        full = bool(q.get("full", False))
        limit = max(1, min(int(q.get("limit") or 12), 50))
        targets = self._resolve_target_scopes(q.get("domain"), q.get("version"))

        rows: list[dict[str, Any]] = []
        for did, ver in targets:
            bundle = _load_cached_bundle(self.data_dir, did, ver)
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
                        "quote": smp["quote"] if full else _clip(smp["quote"], 220, False),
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
            bundle = _load_cached_bundle(self.data_dir, did, ver)
            dom_dir = self.data_dir / "domains" / did
            spec = _read_stage_spec(self.data_dir, did)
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
                    "maturity": _read_maturity_summary(
                        self.data_dir, did, full=full, include_modeling=include_modeling
                    ),
                    "counts_by_type": counts_by_type,
                    "total_gaps": len(filtered),
                    "gaps": out_gaps,
                }
            )

        if len(scope_rows) == 1:
            return {"ok": True, "action": "gaps", **scope_rows[0]}
        return {"ok": True, "action": "gaps", "scopes": scope_rows}

    def _exec_rules(self, q: dict[str, Any]) -> dict[str, Any]:
        kw = str(q.get("query") or "").strip().lower()
        full = bool(q.get("full", False))
        targets = self._resolve_target_scopes(q.get("domain"), q.get("version"))
        if not targets:
            return {"ok": False, "action": "rules", "error": "No target scope available."}

        scope_rows: list[dict[str, Any]] = []
        for did, ver in targets:
            bundle = _load_cached_bundle(self.data_dir, did, ver)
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
                shown = rules_text if full else _clip(rules_text, 4500, False)

            scope_rows.append(
                {
                    "domain_id": bundle.domain_id,
                    "version": bundle.version,
                    "total_chars": len(rules_text),
                    "rules_text": shown,
                }
            )

        if len(scope_rows) == 1:
            return {"ok": True, "action": "rules", **scope_rows[0]}
        return {"ok": True, "action": "rules", "scopes": scope_rows}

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

    def execute_single(self, q: dict[str, Any]) -> dict[str, Any]:
        act = str(q.get("action") or "overview").strip().lower()
        try:
            if act == "overview":
                return self._exec_overview(q)
            if act == "search":
                return self._exec_search(q)
            if act == "inspect":
                return self._exec_inspect(q)
            if act == "paths":
                return self._exec_paths(q)
            if act == "relations":
                return self._exec_relations(q)
            if act == "samples":
                return self._exec_samples(q)
            if act == "gaps":
                return self._exec_gaps(q)
            if act == "rules":
                return self._exec_rules(q)
            if act == "papers":
                return self._exec_papers(q)
            if act == "paper":
                return self._exec_paper(q)
            return {
                "ok": False,
                "action": act,
                "error": f"Unknown action {act!r}; choose overview|search|inspect|paths|relations|samples|gaps|rules|papers|paper.",
            }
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


def make_freehand_graph_tool_handler(
    *,
    agent: fh_agent.Agent,
    data_dir: Path,
    allowed_scopes: list[dict[str, str]] | None = None,
    on_complete: Callable[[int, int], None] | None = None,
) -> Callable[[dict[str, Any], int], str]:
    """Build FreeHand tool handler that persists full JSON to agent.out_path(k) and truncates oversized outputs."""
    executor = OntologyGraphExecutor(data_dir=data_dir, allowed_scopes=allowed_scopes)

    def _handle(args: dict[str, Any], k: int) -> str:
        t0 = time.monotonic()
        payload, rc = executor.execute(args)
        dur = time.monotonic() - t0
        dur_ms = max(1, int(round(dur * 1000)))

        outfile = agent.out_path(k)
        rel_out = f"log/outputs/{outfile.name}"
        payload_with_path = {**payload, "_saved_output": rel_out}

        pretty_bytes = (
            json.dumps(payload_with_path, ensure_ascii=False, indent=2) + "\n"
        ).encode("utf-8")
        outfile.write_bytes(pretty_bytes)

        compact_text = json.dumps(payload_with_path, ensure_ascii=False)
        agent.meta["graph_calls"] = int(agent.meta.get("graph_calls", 0)) + 1
        agent.journal(
            "tool_result",
            tool=GRAPH_TOOL_NAME,
            exit_code=rc,
            duration_s=round(dur, 3),
            chars=len(compact_text),
            output=str(outfile),
        )
        if on_complete is not None:
            on_complete(rc, dur_ms)

        limit = int(agent.cfg.get("tool_output_max_chars") or 40000)
        shown = fh_agent.truncate_middle(compact_text, limit, str(outfile))
        return f"{shown}\n[exit {rc}, {dur:.2f}s]"

    return _handle
