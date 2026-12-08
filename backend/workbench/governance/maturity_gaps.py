"""Declarative stage mapping and factual gap extraction (ADR 0007)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from workbench.meta_schema.models import (
    BaseOntologyTerm,
    GapCandidate,
    OntologyBundle,
    ProcessStageId,
    StageMappingSpec,
)

ALL_STAGES: tuple[ProcessStageId, ...] = ("recipe", "process", "characterize", "quality")
_STAGE_ORDER: dict[str, int] = {s: i for i, s in enumerate(ALL_STAGES)}


def _sort_stages(stages: set[ProcessStageId]) -> list[ProcessStageId]:
    return sorted(stages, key=lambda s: _STAGE_ORDER[s])


def _build_entity_ancestors(bundle: OntologyBundle) -> dict[str, set[str]]:
    """Compute transitive ancestor set (including self) for each entity code, cycle-safe."""
    parent_map = {e.code: e.parent for e in bundle.entity_types}
    ancestors: dict[str, set[str]] = {}
    for code in parent_map:
        seen: set[str] = set()
        curr: str | None = code
        while curr and curr not in seen:
            seen.add(curr)
            curr = parent_map.get(curr)
        ancestors[code] = seen
    return ancestors


def _match_direct_rules(
    term: BaseOntologyTerm,
    spec: StageMappingSpec,
    entity_ancestors: set[str] | None = None,
) -> set[ProcessStageId]:
    matched: set[ProcessStageId] = set()
    mod = (term.module or "").strip()
    name_lower = term.name.lower()
    code = term.code

    for rule in spec.rules:
        if code in rule.explicit_codes:
            matched.add(rule.stage)
            continue
        if entity_ancestors and any(a in rule.ancestor_codes for a in entity_ancestors):
            matched.add(rule.stage)
            continue
        if mod and mod in rule.modules:
            matched.add(rule.stage)
            continue
        if any(kw and kw.lower() in name_lower for kw in rule.name_keywords):
            matched.add(rule.stage)
            continue
    return matched


def resolve_term_stages(
    bundle: OntologyBundle, spec: StageMappingSpec
) -> dict[str, Any]:
    """Resolve stage membership and shared_foundation classification for all terms in a bundle."""
    ancestors_map = _build_entity_ancestors(bundle)
    shared_codes_cfg = set(spec.shared_foundation_codes)
    shared_mods_cfg = set(spec.shared_foundation_modules)

    term_stages: dict[str, list[ProcessStageId]] = {}
    shared_foundation_codes: set[str] = set()
    by_stage: dict[ProcessStageId, list[str]] = {s: [] for s in ALL_STAGES}

    # 1. Resolve entity types first (using ancestor closure + direct rules)
    entity_stage_sets: dict[str, set[ProcessStageId]] = {}
    for ent in bundle.entity_types:
        ancestors = ancestors_map.get(ent.code, {ent.code})
        matched = _match_direct_rules(ent, spec, entity_ancestors=ancestors)
        ordered = _sort_stages(matched)
        entity_stage_sets[ent.code] = matched
        term_stages[ent.code] = ordered

        is_cfg_shared = (
            ent.code in shared_codes_cfg
            or ((ent.module or "").strip() in shared_mods_cfg and not matched)
        )
        if is_cfg_shared or len(matched) == 0 or len(matched) == len(ALL_STAGES):
            shared_foundation_codes.add(ent.code)

        for st in ordered:
            by_stage[st].append(ent.code)

    # 2. Resolve relations, properties, and parameters (direct rules + endpoint/owner propagation)
    def _propagate_from_entities(entity_codes: list[str]) -> set[ProcessStageId]:
        propagated: set[ProcessStageId] = set()
        for ecode in entity_codes:
            if ecode in shared_codes_cfg:
                continue
            propagated.update(entity_stage_sets.get(ecode, set()))
        return propagated

    for rel in bundle.relation_types:
        matched = _match_direct_rules(rel, spec)
        matched.update(_propagate_from_entities([*rel.source, *rel.target]))
        ordered = _sort_stages(matched)
        term_stages[rel.code] = ordered
        if (
            rel.code in shared_codes_cfg
            or len(matched) == 0
            or len(matched) == len(ALL_STAGES)
        ):
            shared_foundation_codes.add(rel.code)
        for st in ordered:
            by_stage[st].append(rel.code)

    for prop in bundle.properties:
        matched = _match_direct_rules(prop, spec)
        matched.update(_propagate_from_entities(prop.owners))
        ordered = _sort_stages(matched)
        term_stages[prop.code] = ordered
        if (
            prop.code in shared_codes_cfg
            or len(matched) == 0
            or len(matched) == len(ALL_STAGES)
        ):
            shared_foundation_codes.add(prop.code)
        for st in ordered:
            by_stage[st].append(prop.code)

    for param in bundle.parameter_catalog:
        matched = _match_direct_rules(param, spec)
        matched.update(_propagate_from_entities(param.owners))
        ordered = _sort_stages(matched)
        term_stages[param.code] = ordered
        if (
            param.code in shared_codes_cfg
            or len(matched) == 0
            or len(matched) == len(ALL_STAGES)
        ):
            shared_foundation_codes.add(param.code)
        for st in ordered:
            by_stage[st].append(param.code)

    return {
        "domain_id": bundle.domain_id,
        "term_stages": term_stages,
        "shared_foundation_codes": sorted(shared_foundation_codes),
        "by_stage": by_stage,
    }


def _merge_gap_state(
    gap: GapCandidate, gap_states: dict[str, dict[str, Any]]
) -> GapCandidate:
    state = gap_states.get(gap.gap_id)
    if not state:
        return gap
    return gap.model_copy(
        update={
            "confirmation_state": state.get(
                "confirmation_state", gap.confirmation_state
            ),
            "linked_proposal_id": state.get(
                "linked_proposal_id", gap.linked_proposal_id
            ),
        }
    )


def extract_factual_gaps(
    domain_dir: Path,
    bundle: OntologyBundle,
    spec: StageMappingSpec,
    gap_states: dict[str, dict[str, Any]] | None = None,
) -> list[GapCandidate]:
    """Extract verifiable factual gaps from 3 bundle/audit sources plus SQLite owner_registered gaps."""
    states = gap_states or {}
    stage_info = resolve_term_stages(bundle, spec)
    term_stages: dict[str, list[ProcessStageId]] = stage_info["term_stages"]
    gaps: list[GapCandidate] = []
    seen_ids: set[str] = set()

    # Source 1: candidate_or_missing_quote
    for kind, items in (
        ("entity", bundle.entity_types),
        ("relation", bundle.relation_types),
        ("attribute", bundle.properties),
        ("parameter", bundle.parameter_catalog),
    ):
        for term in items:
            if term.lifecycle_status == "deprecated":
                continue
            status_text = f"{term.audit_status} {term.adoption_status}".strip()
            is_candidate = "候选" in status_text or "candidate" in status_text.lower()
            is_project_skeleton = (
                "项目公共语义骨架" in status_text or "项目设计" in status_text
            )
            missing_quote = not term.evidence and not (term.source_note or "").strip()

            if is_candidate or (not is_project_skeleton and missing_quote):
                gap_id = f"gap:term:{term.code}"
                stages = term_stages.get(term.code, [])
                stage = stages[0] if stages else None
                reason_parts: list[str] = []
                if is_candidate:
                    reason_parts.append(f"候选/待审状态: {term.audit_status or term.adoption_status}")
                if missing_quote:
                    reason_parts.append("缺少 evidence 原文引句与 source_note")
                gap = GapCandidate(
                    gap_id=gap_id,
                    domain_id=bundle.domain_id,
                    gap_type="candidate_or_missing_quote",
                    stage=stage,
                    target_code=term.code,
                    target_name=term.name,
                    summary=f"[{kind}] {term.name} ({term.code})：{'；'.join(reason_parts)}",
                    evidence_detail=term.source_note or term.audit_status or term.adoption_status,
                )
                gaps.append(_merge_gap_state(gap, states))
                seen_ids.add(gap_id)

    # Source 2: missing_source_file
    for src in bundle.sources:
        local_rel = (src.local_file or "").strip()
        is_local_marker = local_rel != "" or (src.url or "").strip() == "本地全文"
        if not is_local_marker:
            continue
        exists = bool(local_rel) and (domain_dir / local_rel).exists()
        if not exists:
            gap_id = f"gap:source:{src.id}"
            detail = (
                f"声明路径 {local_rel!r} 未随数据仓打包"
                if local_rel
                else "标记为'本地全文'但未附带 local_file 文件"
            )
            gap = GapCandidate(
                gap_id=gap_id,
                domain_id=bundle.domain_id,
                gap_type="missing_source_file",
                stage=None,
                target_code=src.id,
                target_name=src.name,
                summary=f"来源文献 [{src.id}] {src.name} 本地原文未随包",
                evidence_detail=f"{detail} | DOI={src.doi or '-'} | {src.reading_status}",
            )
            gaps.append(_merge_gap_state(gap, states))
            seen_ids.add(gap_id)

    # Source 3: historical_unconfirmed (history-audits/*.json non-v* files' remaining[])
    audits_dir = domain_dir / "history-audits"
    if audits_dir.exists():
        for audit_file in sorted(audits_dir.glob("*.json")):
            if audit_file.name.lower().startswith("v"):
                continue
            try:
                data = json.loads(audit_file.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                continue
            if not isinstance(data, dict):
                continue
            remaining = data.get("remaining")
            if not isinstance(remaining, list):
                continue
            for idx, item in enumerate(remaining):
                gap_id = f"gap:audit:{audit_file.stem}:{idx}"
                text = str(item).strip()
                if not text:
                    continue
                gap = GapCandidate(
                    gap_id=gap_id,
                    domain_id=bundle.domain_id,
                    gap_type="historical_unconfirmed",
                    stage=None,
                    target_code=None,
                    target_name=audit_file.stem,
                    summary=text,
                    evidence_detail=f"来源审计记录：{audit_file.name} (remaining[{idx}])",
                )
                gaps.append(_merge_gap_state(gap, states))
                seen_ids.add(gap_id)

    # Source 4: owner_registered from SQLite gap_states
    for gap_id, state in sorted(states.items()):
        if gap_id in seen_ids:
            continue
        if state.get("gap_type") != "owner_registered":
            continue
        gaps.append(
            GapCandidate(
                gap_id=gap_id,
                domain_id=bundle.domain_id,
                gap_type="owner_registered",
                stage=state.get("stage"),
                target_code=state.get("target_code"),
                target_name=state.get("target_name") or "",
                summary=state.get("summary") or "(负责人登记缺口)",
                evidence_detail=state.get("evidence_detail") or "",
                confirmation_state=state.get("confirmation_state") or "unconfirmed",
                linked_proposal_id=state.get("linked_proposal_id"),
            )
        )

    return gaps
