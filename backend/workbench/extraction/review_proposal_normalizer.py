"""Host-side localhost loopback HTTP bridge for whitelisted academic search/fetch and deterministic + G11 draft review."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any


from workbench.extraction.path_safety import UnsafeWorkspacePathError, safe_read_bytes_no_symlink
from workbench.meta_schema.models import LiteratureAlignmentManifest, OntologyBundle
from workbench.meta_schema.verbatim_matcher import ParsedDocument, parse_structured_markdown

GROUPS = ("entity_types", "relation_types", "properties", "parameter_catalog")
REVIEWER_MAX_TOKENS = 8192


def _build_sources_payload_for_reviewer(
    *,
    parsed_docs: dict[str, ParsedDocument],
    entry_by_sid: dict[str, Any],
    verified_evidence: list[dict[str, Any]],
    max_total_chars: int,
) -> list[dict[str, Any]]:
    """Assemble full-text sources for `ontology-auto-review-v1`, trimming only uncited filler if total exceeds context budget."""
    total_raw_chars = sum(len(doc.raw_text) for doc in parsed_docs.values())
    if total_raw_chars <= max_total_chars or not parsed_docs:
        return [
            {
                "source_id": sid,
                "doi": entry_by_sid[sid].doi if sid in entry_by_sid else None,
                "title": entry_by_sid[sid].title if sid in entry_by_sid else sid,
                "text": doc.raw_text,
            }
            for sid, doc in parsed_docs.items()
        ]

    per_doc_budget = max(24000, max_total_chars // max(1, len(parsed_docs)))
    cited_locs_by_sid: dict[str, set[str]] = {}
    cited_quotes_by_sid: dict[str, list[str]] = {}
    for ev in verified_evidence:
        sid = str(ev.get("source_id") or "")
        if not sid or sid == "S0":
            continue
        if ev.get("location"):
            cited_locs_by_sid.setdefault(sid, set()).add(str(ev["location"]))
        if ev.get("quote"):
            cited_quotes_by_sid.setdefault(sid, []).append(str(ev["quote"]))

    out: list[dict[str, Any]] = []
    for sid, doc in parsed_docs.items():
        if len(doc.raw_text) <= per_doc_budget:
            text_val = doc.raw_text
        else:
            must_keep_indices: set[int] = set()
            for idx in range(min(8, len(doc.blocks))):
                must_keep_indices.add(idx)
            for idx in range(max(0, len(doc.blocks) - 6), len(doc.blocks)):
                must_keep_indices.add(idx)
            locs = cited_locs_by_sid.get(sid, set())
            quotes = cited_quotes_by_sid.get(sid, [])
            for idx, blk in enumerate(doc.blocks):
                if blk.location in locs or any(q in blk.text for q in quotes):
                    for neighbor in range(max(0, idx - 1), min(len(doc.blocks), idx + 2)):
                        must_keep_indices.add(neighbor)
            kept_parts: list[str] = []
            used_chars = 0
            for idx in sorted(must_keep_indices):
                blk = doc.blocks[idx]
                chunk = f"[{blk.location}] {blk.text}"
                kept_parts.append(chunk)
                used_chars += len(chunk) + 2
            if used_chars < per_doc_budget:
                for idx, blk in enumerate(doc.blocks):
                    if idx in must_keep_indices:
                        continue
                    chunk = f"[{blk.location}] {blk.text}"
                    if used_chars + len(chunk) > per_doc_budget:
                        break
                    kept_parts.append(chunk)
                    used_chars += len(chunk) + 2
            text_val = "\n\n".join(kept_parts)
        out.append(
            {
                "source_id": sid,
                "doi": entry_by_sid[sid].doi if sid in entry_by_sid else None,
                "title": entry_by_sid[sid].title if sid in entry_by_sid else sid,
                "text": text_val,
            }
        )
    return out


def _load_workspace_corpus(
    corpus_root: Path, domain_id: str, baseline_version: str
) -> tuple[LiteratureAlignmentManifest, dict[str, ParsedDocument]]:
    try:
        raw_manifest = safe_read_bytes_no_symlink(corpus_root, "literature-manifest.json")
        manifest = LiteratureAlignmentManifest.model_validate_json(
            raw_manifest.decode("utf-8")
        )
    except (FileNotFoundError, UnsafeWorkspacePathError):
        manifest = LiteratureAlignmentManifest(
            domain_id=domain_id,
            baseline_version=baseline_version,
            generated_at=datetime.now(timezone.utc).isoformat(),
            summary={
                "included": 0,
                "excluded_pending_review": 0,
                "unaligned": 0,
                "unreadable_scan": 0,
            },
            entries=[],
        )

    parsed_docs: dict[str, ParsedDocument] = {}
    for entry in manifest.entries:
        if entry.inclusion_status == "included":
            candidates = [
                p
                for p in (
                    entry.parsed_rel_path,
                    f"papers/{entry.source_id}.md",
                    f"sources/{entry.source_id}.md",
                )
                if p
            ]
            md_bytes: bytes | None = None
            for rel_cand in candidates:
                try:
                    md_bytes = safe_read_bytes_no_symlink(corpus_root, rel_cand)
                    break
                except (FileNotFoundError, UnsafeWorkspacePathError):
                    continue
            if md_bytes is None:
                continue
            parsed_docs[entry.source_id] = parse_structured_markdown(
                md_bytes.decode("utf-8"),
                source_id=entry.source_id,
            )
    return manifest, parsed_docs


def _normalize_proposal_payload(
    raw: dict[str, Any],
    *,
    companion_notes: dict[str, Any] | None = None,
    baseline_codes: set[str] | None = None,
) -> tuple[dict[str, Any], list[str]]:
    """Normalize agent draft JSON (plus optional `modeling-notes.json`) into canonical proposal dict."""
    pre_errors: list[str] = []
    if not isinstance(raw, dict):
        return {}, ["草稿顶层必须为 JSON 对象。"]

    notes_dict = companion_notes if isinstance(companion_notes, dict) else {}
    analysis = raw.get("analysis")
    if not isinstance(analysis, dict):
        if notes_dict.get("scope") or notes_dict.get("competency_questions"):
            analysis = {
                "scope": notes_dict.get("scope") or "",
                "competency_questions": notes_dict.get("competency_questions") or [],
                "modeling_decisions": notes_dict.get("assumptions")
                or ["遵循 TBox 类与实例分离及文献逐字引句规范"],
            }
        else:
            pre_errors.append(
                "缺少必填对象 `analysis`（须含 `scope`, `competency_questions`, `modeling_decisions`）。"
            )
            analysis = {}
    scope = str(analysis.get("scope") or notes_dict.get("scope") or "").strip()
    cqs = analysis.get("competency_questions") or notes_dict.get("competency_questions")
    decisions = analysis.get("modeling_decisions") or notes_dict.get("assumptions")
    if not scope:
        pre_errors.append("`analysis.scope` 必须为非空字符串。")
    if not isinstance(cqs, list) or not cqs or any(
        not isinstance(x, str) or not x.strip() for x in cqs
    ):
        pre_errors.append("`analysis.competency_questions` 必须为非空字符串数组（1–5 个能力问题）。")
    if (
        not isinstance(decisions, list)
        or not decisions
        or any(not isinstance(x, str) or not x.strip() for x in decisions)
    ):
        pre_errors.append(
            "`analysis.modeling_decisions` 必须为非空字符串数组（记录类/实例/复用取舍理由）。"
        )

    has_explicit_additions = isinstance(raw.get("additions"), dict)
    is_full_kg_closure = not has_explicit_additions and raw.get("format") == "kg-ontology-1"
    additions_src = raw["additions"] if has_explicit_additions else raw
    additions: dict[str, list[dict[str, Any]]] = {g: [] for g in GROUPS}
    inline_evidence: list[dict[str, Any]] = []

    for g in GROUPS:
        arr = additions_src.get(g, [])
        if arr is None:
            arr = []
        if not isinstance(arr, list):
            pre_errors.append(f"`additions.{g}` 必须为数组。")
            continue
        for idx, item in enumerate(arr):
            if not isinstance(item, dict) or not str(item.get("code") or "").strip():
                pre_errors.append(f"`additions.{g}[{idx}]` 必须为含非空 `code` 的对象。")
                continue
            item_copy = dict(item)
            code = str(item_copy["code"]).strip()
            if is_full_kg_closure and baseline_codes and code in baseline_codes:
                continue
            item_copy["code"] = code
            if is_full_kg_closure:
                item_copy.pop("iri", None)
                item_copy.pop("upstream_refs", None)
            if isinstance(item_copy.get("evidence"), list):
                for ev in item_copy.pop("evidence"):
                    if isinstance(ev, dict):
                        inline_evidence.append({"code": code, **ev})
            additions[g].append(item_copy)

    raw_ev_list = raw.get("evidence")
    evidence_list: list[dict[str, Any]] = []
    if isinstance(raw_ev_list, list):
        for ev in raw_ev_list:
            if isinstance(ev, dict):
                evidence_list.append(dict(ev))
    evidence_list.extend(inline_evidence)

    ev_codes_present = {str(e.get("code") or "").strip() for e in evidence_list}
    notes_terms = notes_dict.get("terms") if isinstance(notes_dict.get("terms"), dict) else {}
    for t_code, t_info in notes_terms.items():
        if t_code in ev_codes_present or not isinstance(t_info, dict):
            continue
        reason_fallback = str(t_info.get("reason") or t_info.get("why_needed") or "").strip()
        for ev in t_info.get("evidence") or []:
            if isinstance(ev, dict):
                evidence_list.append(
                    {
                        "code": str(t_code).strip(),
                        "source_id": ev.get("source_id") or "",
                        "location": ev.get("location") or "",
                        "quote": ev.get("quote") or "",
                        "modeling_reason": ev.get("modeling_reason") or reason_fallback,
                    }
                )

    conflicts = (
        raw.get("conflicts")
        if isinstance(raw.get("conflicts"), list)
        else (
            notes_dict.get("open_questions")
            if isinstance(notes_dict.get("open_questions"), list)
            else []
        )
    )
    rules_add = str(
        raw.get("extraction_rules_addition")
        or raw.get("extraction_rules")
        or raw.get("domain_rules")
        or ""
    ).strip()

    canonical = {
        "analysis": {
            "scope": scope,
            "competency_questions": cqs if isinstance(cqs, list) else [],
            "modeling_decisions": decisions if isinstance(decisions, list) else [],
        },
        "additions": additions,
        "evidence": evidence_list,
        "conflicts": conflicts,
        "extraction_rules_addition": rules_add,
    }
    return canonical, pre_errors


def _is_s0_skeleton_evidence(ev_item: dict[str, Any]) -> bool:
    raw_sid = str(ev_item.get("source_id") or "").strip()
    raw_sk = str(ev_item.get("source_kind") or "").strip()
    return raw_sid == "S0" or raw_sk == "project_design"


def _compact_baseline_for_reviewer(baseline: OntologyBundle) -> dict[str, Any]:
    """Compact representation of baseline ontology so G11 reviewer sees all existing codes/names/parents/units."""
    return {
        "domain": baseline.domain_name,
        "version": baseline.version,
        "domain_rules": baseline.domain_rules,
        "entity_types": [
            {
                "code": e.code,
                "name": e.name,
                "parent": e.parent,
                "module": e.module,
                "definition": (e.definition or "")[:140],
            }
            for e in baseline.entity_types
            if e.lifecycle_status != "deprecated"
        ],
        "relation_types": [
            {
                "code": r.code,
                "name": r.name,
                "source": list(r.source),
                "target": list(r.target),
                "definition": (r.definition or "")[:140],
            }
            for r in baseline.relation_types
            if r.lifecycle_status != "deprecated"
        ],
        "properties": [
            {
                "code": p.code,
                "name": p.name,
                "owners": list(p.owners),
                "datatype": p.datatype,
                "definition": (p.definition or "")[:140],
            }
            for p in baseline.properties
            if p.lifecycle_status != "deprecated"
        ],
        "parameter_catalog": [
            {
                "code": pm.code,
                "name": pm.name,
                "units": list(pm.units),
                "definition": (pm.definition or "")[:140],
            }
            for pm in baseline.parameter_catalog
            if pm.lifecycle_status != "deprecated"
        ],
    }
