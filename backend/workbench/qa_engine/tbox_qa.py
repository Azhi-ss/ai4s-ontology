"""Citation-bound TBox question answering over retrieved subgraphs and evidence (ADR 0008)."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import httpx

from workbench.meta_schema.models import OntologyBundle
from workbench.qa_engine.graph_explorer import find_relation_paths, search_tbox

_STOP_WORDS = {
    "什么",
    "哪个",
    "哪些",
    "怎么",
    "如何",
    "请问",
    "是否",
    "有没有",
    "依据",
    "关联",
    "属于",
    "是什么",
    "可以",
    "以及",
    "或者",
    "为什么",
}

_TOKEN_RE = re.compile(r"[A-Za-z0-9_./-]+|[\u4e00-\u9fff]{2,}")
_CITATION_TAG_RE = re.compile(r"\[[^\]]+@[^\]]+\|[^\]]+\]")
_LLM_REFUSAL_MARKERS = ("拒答", "无法回答", "证据不足", "未检索到", "没有足够证据")


def _extract_question_candidates(
    bundle: OntologyBundle, question: str
) -> list[str]:
    """Identify matching active ontology term names/codes/DOIs and informative query tokens."""
    q = (question or "").strip()
    if not q:
        return []
    q_lower = q.lower()
    candidates: list[str] = []

    all_terms = [
        t
        for t in (
            list(bundle.entity_types)
            + list(bundle.relation_types)
            + list(bundle.properties)
            + list(bundle.parameter_catalog)
        )
        if t.lifecycle_status != "deprecated"
    ]
    all_terms.sort(key=lambda t: len(t.name), reverse=True)
    for term in all_terms:
        if len(term.code) >= 3 and term.code.lower() in q_lower:
            candidates.append(term.code)
        if len(term.name) >= 2 and term.name.lower() in q_lower:
            candidates.append(term.name)

    for src in bundle.sources:
        if src.doi and src.doi.lower() in q_lower:
            candidates.append(src.doi)

    for tok in _TOKEN_RE.findall(q):
        if tok in _STOP_WORDS:
            continue
        if len(tok) >= 2 and tok not in candidates:
            candidates.append(tok)

    return candidates[:8]


def _has_verifiable_evidence(hit: dict[str, Any]) -> bool:
    """Return True only when the matched term has at least one EvidenceAnchor or non-empty source_note."""
    return bool(hit.get("evidence")) or bool((hit.get("source_note") or "").strip())


def _format_citation(
    code: str, version: str, evidence: list[dict[str, Any]], source_note: str
) -> str:
    if evidence:
        ev = evidence[0]
        src = ev.get("source_id") or "source"
        doi = ev.get("doi")
        ref = f"{src}/{doi}" if doi else src
        return f"[{code} @ {version} | {ref}]"
    note = source_note.strip()
    return f"[{code} @ {version} | {note}]"


def _deterministic_synthesis(
    bundle: OntologyBundle,
    hits: list[dict[str, Any]],
    paths: list[dict[str, Any]],
) -> tuple[str, list[dict[str, Any]]]:
    citations: list[dict[str, Any]] = []
    lines: list[str] = [
        f"基于领域本体 **{bundle.domain_name} ({bundle.domain_id} @ {bundle.version})** 检索到 {len(hits)} 项有据词项："
    ]

    for hit in hits[:6]:
        cite = _format_citation(
            hit["code"],
            bundle.version,
            hit.get("evidence", []),
            hit.get("source_note", ""),
        )
        ev_first = hit["evidence"][0] if hit.get("evidence") else {}
        quote_kind_val = (
            ev_first.get("quote_kind") or "verbatim_quote"
            if ev_first.get("quote")
            else "source_summary"
        )
        is_summary = quote_kind_val == "source_summary" or ev_first.get("source_id") == "S0"
        citations.append(
            {
                "code": hit["code"],
                "name": hit["name"],
                "version": bundle.version,
                "source_id": ev_first.get("source_id"),
                "doi": ev_first.get("doi"),
                "location": ev_first.get("location", ""),
                "quote": ev_first.get("quote", ""),
                "quote_kind": "source_summary" if is_summary else "verbatim_quote",
                "citation_tag": cite,
            }
        )
        extra = ""
        if hit.get("units"):
            extra = f"（单位：{', '.join(hit['units'])}）"
        if ev_first.get("quote"):
            quote_snip = (
                f" 来源摘要（非论文原话）：{ev_first['quote']}"
                if is_summary
                else f" 原文引句：\"{ev_first['quote']}\""
            )
        else:
            quote_snip = ""
        lines.append(
            f"- **{hit['name']}** ({hit['kind']}) {cite}{extra}：{hit.get('definition') or hit.get('why_needed') or ''}{quote_snip}"
        )

    if paths:
        lines.append("")
        lines.append("相关允许关系路径：")
        for p in paths[:3]:
            lines.append(f"- {p['summary']}（{p['hops']} 跳）")

    return "\n".join(lines), citations


def answer_tbox_question(
    sqlite_path: Path | None,
    bundle: OntologyBundle,
    question: str,
    llm_config: dict[str, Any] | None = None,
    stage_assignments: dict[str, list[str]] | None = None,
) -> dict[str, Any]:
    """Answer a TBox question strictly grounded in active terms with EvidenceAnchors/source_note, refusing otherwise."""
    q = (question or "").strip()
    if not q:
        return {
            "question": q,
            "domain_id": bundle.domain_id,
            "version": bundle.version,
            "refused": True,
            "mode": "refused_no_evidence",
            "answer": "问题为空，无法在本体发布版中检索对应概念与证据。",
            "citations": [],
            "matched_terms": [],
            "paths": [],
        }

    candidates = _extract_question_candidates(bundle, q)
    hits_by_code: dict[str, dict[str, Any]] = {}

    for q_part in [q, *candidates]:
        for hit in search_tbox(sqlite_path, bundle, q_part, limit=8, include_deprecated=False):
            code = hit["code"]
            if code not in hits_by_code or hit["score"] > hits_by_code[code]["score"]:
                hits_by_code[code] = hit

    all_hits = sorted(
        hits_by_code.values(),
        key=lambda h: (-float(h["score"]), h["name"]),
    )[:10]
    grounded_hits = [h for h in all_hits if _has_verifiable_evidence(h)]

    if not grounded_hits:
        return {
            "question": q,
            "domain_id": bundle.domain_id,
            "version": bundle.version,
            "refused": True,
            "mode": "refused_no_evidence",
            "answer": (
                f"拒答：当前本体发布版 {bundle.domain_name} ({bundle.domain_id} @ {bundle.version}) "
                f"中未检索到与问题「{q}」匹配且附带 EvidenceAnchor/来源依据的受控词项，不作无据作答。"
            ),
            "citations": [],
            "matched_terms": [],
            "paths": [],
        }

    paths: list[dict[str, Any]] = []
    entity_hits = [h for h in grounded_hits if h["kind"] == "entity"]
    if len(entity_hits) >= 2:
        paths = find_relation_paths(
            bundle,
            entity_hits[0]["code"],
            target_code=entity_hits[1]["code"],
            max_hops=4,
            max_results=3,
            stage_assignments=stage_assignments,
        )
    elif len(entity_hits) == 1:
        param_hits = [h for h in grounded_hits if h["kind"] == "parameter"]
        paths = find_relation_paths(
            bundle,
            entity_hits[0]["code"],
            target_code=param_hits[0]["code"] if param_hits else None,
            target_stage_or_kind="parameter" if not param_hits else None,
            max_hops=5,
            max_results=3,
            stage_assignments=stage_assignments,
        )

    answer_text, citations = _deterministic_synthesis(bundle, grounded_hits, paths)
    mode = "deterministic_citation_synthesis"
    refused = False

    cfg = llm_config or {}
    api_key = (cfg.get("llm_api_key") or "").strip()
    base_url = (cfg.get("llm_base_url") or "").strip()
    model = (cfg.get("llm_model") or "gpt-4o-mini").strip()

    if api_key and base_url:
        context_block = answer_text
        try:
            resp = httpx.post(
                f"{base_url.rstrip('/')}/chat/completions",
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": model,
                    "temperature": 0.1,
                    "messages": [
                        {
                            "role": "system",
                            "content": (
                                "你是行业本体（TBox）证据问答助手。只能依据给定的检索结果、允许关系路径和证据回答问题，"
                                "每个结论必须保留 [code @ version | source_id/DOI] 格式引用；仅原文引句（verbatim_quote）允许加引号，"
                                "来源摘要（source_summary）必须标明为来源摘要/归纳且严禁加引号伪装成论文原话；若给定证据不足以回答，必须以“拒答：”开头明确拒答。"
                            ),
                        },
                        {
                            "role": "user",
                            "content": f"问题：{q}\n\n检索证据：\n{context_block}",
                        },
                    ],
                },
                timeout=20.0,
            )
            resp.raise_for_status()
            data = resp.json()
            llm_reply = (
                data.get("choices", [{}])[0]
                .get("message", {})
                .get("content", "")
                .strip()
            )
            if llm_reply:
                has_cites = bool(_CITATION_TAG_RE.search(llm_reply))
                starts_refusal = llm_reply.startswith("拒答")
                mentions_refusal = any(m in llm_reply for m in _LLM_REFUSAL_MARKERS)
                if starts_refusal or (mentions_refusal and not has_cites):
                    refused = True
                    mode = "llm_refused_insufficient_evidence"
                    answer_text = llm_reply
                    citations = []
                else:
                    answer_text = llm_reply
                    mode = "llm_citation_synthesis"
        except Exception:
            mode = "deterministic_citation_synthesis"

    return {
        "question": q,
        "domain_id": bundle.domain_id,
        "version": bundle.version,
        "refused": refused,
        "mode": mode,
        "answer": answer_text,
        "citations": citations,
        "matched_terms": grounded_hits,
        "paths": paths,
    }
