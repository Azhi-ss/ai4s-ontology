"""FreeHand Function-Calling tool specification and handler facade for `ontology_graph`."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Callable

from workbench.meta_schema.models import OntologyBundle
from workbench.qa_engine.freehand_runtime import agent as fh_agent
from workbench.qa_engine.graph_executor import OntologyGraphExecutor
from workbench.qa_engine.graph_loader import (
    _BUNDLE_MEM_CACHE,
    clip_text as _clip,
    format_code_label as _code_label,
    format_ref_short as _format_ref_short,
    load_cached_bundle as _load_cached_bundle,
    read_domain_display_name as _read_domain_display_name,
    read_maturity_summary as _read_maturity_summary,
    read_stage_assignments as _read_stage_assignments,
    read_stage_spec as _read_stage_spec,
)

GRAPH_TOOL_NAME = "ontology_graph"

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


def make_freehand_graph_tool_handler(
    *,
    agent: fh_agent.Agent,
    data_dir: Path,
    allowed_scopes: list[dict[str, str]] | None = None,
    baseline_bundle: OntologyBundle | None = None,
    on_complete: Callable[[int, int], None] | None = None,
) -> Callable[[dict[str, Any], int], str]:
    """Build FreeHand tool handler that persists full JSON to agent.out_path(k) and truncates oversized outputs."""
    executor = OntologyGraphExecutor(
        data_dir=data_dir,
        allowed_scopes=allowed_scopes,
        baseline_bundle=baseline_bundle,
    )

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


__all__ = [
    "GRAPH_TOOL_NAME",
    "OntologyGraphExecutor",
    "_BUNDLE_MEM_CACHE",
    "_clip",
    "_code_label",
    "_format_ref_short",
    "_load_cached_bundle",
    "_read_domain_display_name",
    "_read_maturity_summary",
    "_read_stage_assignments",
    "_read_stage_spec",
    "format_graph_call_summary",
    "make_freehand_graph_tool_handler",
    "ontology_graph_tool_spec",
    "synthesize_graph_description",
]
