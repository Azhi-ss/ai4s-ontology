"""StructuralGate G08 (evidence completeness), G09 (verbatim quote verification), and G10 (deprecation isolation)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Iterable

from workbench.meta_schema.models import (
    BaseOntologyTerm,
    LiteratureAlignmentManifest,
    LiteratureManifestEntry,
    OntologyBundle,
    OntologyPatch,
    TermKind,
    classify_term_adoption,
)
from workbench.meta_schema.verbatim_matcher import (
    ParsedDocument,
    VerbatimAmbiguityError,
    is_coarse_or_empty_location,
    locate_quote_in_document,
)


def _downgrade_term_to_candidate(term: BaseOntologyTerm, rule_id: str, reason: str) -> None:
    """Downgrade an unverified formal term to candidate ('待专家审定') in-place (§5.2)."""
    term.adoption_status = "设计候选，待专家审定"
    term.audit_status = f"待专家审定（{rule_id}自动降级：{reason}）"


@dataclass
class GateEvalContext:
    """Shared context for G08–G10 evidence completeness, verbatim matching, and deprecation checks."""

    baseline: OntologyBundle | None
    patch: OntologyPatch
    merged: OntologyBundle
    iter_bundle_terms: Callable[[OntologyBundle], Iterable[tuple[TermKind, BaseOntologyTerm]]]
    touched_upserts: set[str]
    is_fresh_import: bool
    allow_auto_downgrade: bool
    literature_manifest: LiteratureAlignmentManifest | None
    parsed_docs: dict[str, ParsedDocument] | None
    manifest_entry_by_sid: dict[str, LiteratureManifestEntry]
    downgraded_codes: list[str]
    add_error: Callable[..., None]
    add_warning: Callable[..., None]
    major_rebuild: bool = False


def evaluate_evidence_and_deprecation_rules(ctx: GateEvalContext) -> None:
    baseline = ctx.baseline
    patch = ctx.patch
    merged = ctx.merged
    iter_bundle_terms = ctx.iter_bundle_terms
    touched_upserts = ctx.touched_upserts
    is_fresh_import = ctx.is_fresh_import
    allow_auto_downgrade = ctx.allow_auto_downgrade
    literature_manifest = ctx.literature_manifest
    parsed_docs = ctx.parsed_docs
    manifest_entry_by_sid = ctx.manifest_entry_by_sid
    downgraded_codes = ctx.downgraded_codes
    add_error = ctx.add_error
    add_warning = ctx.add_warning
    # ------------------------------------------------------------------
    # G08: 正式词项证据完整性 (§4.1 五字段齐全且新草稿 quote_kind=="verbatim_quote"；缺则自动降为 candidate + warning，拒降级则 error)
    # ------------------------------------------------------------------
    has_verbatim_corpus = literature_manifest is not None or parsed_docs is not None

    for _kind, term in iter_bundle_terms(merged):
        if term.lifecycle_status == "deprecated":
            continue
        for anchor in term.evidence:
            if not anchor.modeling_reason.strip() and (term.why_needed or "").strip():
                anchor.modeling_reason = term.why_needed.strip()

        category = classify_term_adoption(term)
        is_touched = term.code in touched_upserts or is_fresh_import

        if category == "formal":
            if is_touched:
                # Note: when verbatim corpus is available and location was omitted (e.g. Format ①),
                # G09 will backfill `location` from the matched paragraph; without corpus, `location` must already be non-empty.
                valid_anchors = [
                    ev
                    for ev in term.evidence
                    if ev.source_id.strip()
                    and ev.source_id != "S0"
                    and ev.quote.strip()
                    and ev.modeling_reason.strip()
                    and ev.quote_kind == "verbatim_quote"
                    and (bool(ev.location.strip()) or has_verbatim_corpus)
                ]
                has_illegal_summary_kind = any(
                    ev.source_id != "S0" and ev.quote_kind != "verbatim_quote"
                    for ev in term.evidence
                )
                if not valid_anchors or has_illegal_summary_kind:
                    if has_illegal_summary_kind:
                        reason = "新草稿正式词项的 quote_kind 仅允许 'verbatim_quote'，不得使用 'source_summary'（§4.1）"
                    else:
                        reason = "缺少至少 1 条四要素齐全（source_id / location / quote / modeling_reason）的原文引句证据锚点（§4.1）"
                    if allow_auto_downgrade:
                        _downgrade_term_to_candidate(term, "G08", reason)
                        downgraded_codes.append(term.code)
                        add_warning(
                            "G08",
                            f"正式词项 '{term.code}' {reason}，已自动降级为候选（待专家审定）。",
                            code=term.code,
                            downgraded=True,
                            new_category="candidate",
                        )
                    else:
                        add_error(
                            "G08",
                            f"Formal term '{term.code}' failed §4.1 evidence completeness: {reason}",
                            code=term.code,
                        )
            else:
                has_any_basis = bool(term.evidence) or bool((term.source_note or "").strip())
                if not has_any_basis:
                    add_warning(
                        "G08",
                        f"Existing formal term '{term.code}' lacks evidence anchors and source_note.",
                        code=term.code,
                    )
        elif category == "candidate":
            has_any_basis = bool(term.evidence) or bool((term.source_note or "").strip())
            if not has_any_basis:
                add_warning(
                    "G08",
                    f"Candidate term '{term.code}' lacks evidence anchors and source_note.",
                    code=term.code,
                )
            elif is_touched and any(not ev.source_id.strip() for ev in term.evidence):
                add_warning(
                    "G08",
                    f"Candidate term '{term.code}' has an evidence anchor with unresolved empty source_id.",
                    code=term.code,
                )

    # ------------------------------------------------------------------
    # G09: 正式词项引句逐字校验 (§5.1–§5.2; 命中反查补 location; 未命中自动降为 candidate + warning)
    # ------------------------------------------------------------------
    if has_verbatim_corpus:
        docs_map = parsed_docs or {}
        merged_source_by_id = {s.id: s for s in merged.sources}
        for _kind, term in iter_bundle_terms(merged):
            if term.lifecycle_status == "deprecated":
                continue
            is_touched = term.code in touched_upserts or is_fresh_import
            if not is_touched:
                # 已发布存量词项不重做 (§5.2)
                continue
            if classify_term_adoption(term) != "formal":
                continue

            fail_reasons: list[str] = []
            for anchor in term.evidence:
                if anchor.source_id == "S0":
                    continue
                sid = anchor.source_id.strip()
                m_entry = manifest_entry_by_sid.get(sid)
                if m_entry is None and literature_manifest is not None:
                    src_rec = merged_source_by_id.get(sid)
                    if src_rec is not None:
                        m_entry = literature_manifest.find_entry(
                            source_id=sid,
                            doi=src_rec.doi,
                            local_file=src_rec.local_file,
                            code_number=src_rec.code_number,
                        )
                if literature_manifest is not None:
                    if m_entry is None:
                        fail_reasons.append(f"来源 '{sid}' 未在文献对齐清单中对齐到正式计入原件")
                        continue
                    if m_entry.inclusion_status != "included":
                        fail_reasons.append(f"来源 '{sid}' 状态为 {m_entry.inclusion_status}（非正式计入）")
                        continue
                    if not m_entry.readable:
                        fail_reasons.append(
                            f"来源 '{sid}' 原件为不可读扫描件（{m_entry.unreadable_reason or '文本过少'}）"
                        )
                        continue

                doc = docs_map.get(sid)
                if doc is None and m_entry is not None:
                    doc = docs_map.get(m_entry.source_id)
                if doc is None:
                    fail_reasons.append(f"来源 '{sid}' 缺少可读取的解析文本")
                    continue

                try:
                    hit = locate_quote_in_document(doc, anchor.quote)
                except VerbatimAmbiguityError as exc:
                    fail_reasons.append(f"来源 '{sid}' 引句匹配歧义：{exc}")
                    continue

                if hit is None:
                    snippet = anchor.quote.strip()[:80]
                    fail_reasons.append(f"引句未在来源 '{sid}' 解析原文中连续逐字命中（'{snippet}'）")
                    continue

                # Verbatim hit: normalize exact quote slice & backfill location if empty/coarse (§4.3)
                anchor.quote = hit.matched_quote
                anchor.quote_kind = "verbatim_quote"
                if is_coarse_or_empty_location(anchor.location):
                    anchor.location = hit.location

            if fail_reasons:
                combined_reason = "；".join(fail_reasons)
                if allow_auto_downgrade:
                    _downgrade_term_to_candidate(term, "G09", combined_reason)
                    if term.code not in downgraded_codes:
                        downgraded_codes.append(term.code)
                    add_warning(
                        "G09",
                        f"正式词项 '{term.code}' 逐字校验未通过，已自动降级为候选（待专家审定）：{combined_reason}",
                        code=term.code,
                        downgraded=True,
                        new_category="candidate",
                        reasons=fail_reasons,
                    )
                else:
                    add_error(
                        "G09",
                        f"正式词项 '{term.code}' 逐字校验未通过：{combined_reason}",
                        code=term.code,
                        reasons=fail_reasons,
                    )

    # ------------------------------------------------------------------
    # G10: 软废弃隔离与整包对账确认
    # ------------------------------------------------------------------
    if not ctx.major_rebuild:
        if patch.pending_deprecations:
            sample = ", ".join(patch.pending_deprecations[:5])
            suffix = "..." if len(patch.pending_deprecations) > 5 else ""
            add_error(
                "G10",
                (
                    f"Full snapshot reconciliation has {len(patch.pending_deprecations)} unconfirmed "
                    f"deprecation candidate(s) ({sample}{suffix}); owner must approve or retain each item before release (pending_deprecations)."
                ),
                code=patch.pending_deprecations[0],
                pending_count=len(patch.pending_deprecations),
            )
        if baseline is not None:
            baseline_codes = {term.code for _k, term in iter_bundle_terms(baseline)}
            for entry in patch.entries:
                if entry.op == "delete" and entry.code in baseline_codes:
                    add_error(
                        "G10",
                        f"Published code '{entry.code}' cannot be physically deleted; mark lifecycle_status='deprecated'.",
                        code=entry.code,
                    )

    deprecated_codes = {
        term.code
        for _k, term in iter_bundle_terms(merged)
        if term.lifecycle_status == "deprecated"
    }
    if deprecated_codes:
        for entity in merged.entity_types:
            if entity.lifecycle_status != "deprecated" and entity.parent in deprecated_codes:
                add_error(
                    "G10",
                    f"Active entity '{entity.code}' cannot inherit from deprecated parent '{entity.parent}'.",
                    code=entity.code,
                    deprecated_ref=entity.parent,
                )
        for relation in merged.relation_types:
            if relation.lifecycle_status != "deprecated":
                for ref in (*relation.source, *relation.target):
                    if ref in deprecated_codes:
                        add_error(
                            "G10",
                            f"Active relation '{relation.code}' cannot reference deprecated entity '{ref}'.",
                            code=relation.code,
                            deprecated_ref=ref,
                        )
        for prop in merged.properties:
            if prop.lifecycle_status != "deprecated":
                for owner in prop.owners:
                    if owner in deprecated_codes:
                        add_error(
                            "G10",
                            f"Active property '{prop.code}' cannot reference deprecated owner '{owner}'.",
                            code=prop.code,
                            deprecated_ref=owner,
                        )
        for param in merged.parameter_catalog:
            if param.lifecycle_status != "deprecated":
                for owner in param.owners:
                    if owner in deprecated_codes:
                        add_error(
                            "G10",
                            f"Active parameter '{param.code}' cannot reference deprecated owner '{owner}'.",
                            code=param.code,
                            deprecated_ref=owner,
                        )

