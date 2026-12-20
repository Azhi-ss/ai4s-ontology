"""Pure declarative stage mapping and factual gap extraction shared across modules (ADR 0007)."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from workbench.meta_schema.atlas_v1 import classify_bundle_atlas_modules
from workbench.meta_schema.models import (
    BaseOntologyTerm,
    GapCandidate,
    OntologyBundle,
    ProcessStageId,
    StageMappingSpec,
    classify_term_adoption,
)

ALL_STAGES: tuple[ProcessStageId, ...] = ("recipe", "process", "characterize", "quality")
_STAGE_ORDER: dict[str, int] = {s: i for i, s in enumerate(ALL_STAGES)}


def _sort_stages(stages: set[ProcessStageId]) -> list[ProcessStageId]:
    return sorted(stages, key=lambda s: _STAGE_ORDER[s])


def build_entity_ancestor_chains(bundle: OntologyBundle) -> dict[str, list[str]]:
    """Compute ordered ancestor chain (starting with self) for each entity code, cycle-safe."""
    parent_map = {
        e.code: e.parent
        for e in bundle.entity_types
        if e.lifecycle_status != "deprecated"
    }
    all_parent_map = {e.code: e.parent for e in bundle.entity_types}
    chains: dict[str, list[str]] = {}
    for code in all_parent_map:
        order: list[str] = []
        seen: set[str] = set()
        curr: str | None = code
        lookup = parent_map if code in parent_map else all_parent_map
        while curr and curr not in seen:
            seen.add(curr)
            order.append(curr)
            curr = lookup.get(curr)
        chains[code] = order
    return chains


def _build_entity_ancestors(bundle: OntologyBundle) -> dict[str, set[str]]:
    """Compute transitive ancestor set (including self) for each entity code, cycle-safe."""
    return {code: set(chain) for code, chain in build_entity_ancestor_chains(bundle).items()}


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

    def _propagate_from_entities(entity_codes: list[str]) -> set[ProcessStageId]:
        propagated: set[ProcessStageId] = set()
        for ecode in entity_codes:
            if ecode in shared_codes_cfg:
                continue
            propagated.update(entity_stage_sets.get(ecode, set()))
        return propagated

    def _assign_dependent_collection(items: list[Any], related_fn: Any) -> None:
        for item in items:
            matched = _match_direct_rules(item, spec)
            matched.update(_propagate_from_entities(related_fn(item)))
            ordered = _sort_stages(matched)
            term_stages[item.code] = ordered
            if (
                item.code in shared_codes_cfg
                or len(matched) == 0
                or len(matched) == len(ALL_STAGES)
            ):
                shared_foundation_codes.add(item.code)
            for st in ordered:
                by_stage[st].append(item.code)

    _assign_dependent_collection(bundle.relation_types, lambda r: [*r.source, *r.target])
    _assign_dependent_collection(bundle.properties, lambda p: p.owners)
    _assign_dependent_collection(bundle.parameter_catalog, lambda p: p.owners)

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
            "module_id": state.get("module_id") or gap.module_id,
        }
    )


def is_actionable_gap(gap: GapCandidate) -> bool:
    """Return True when a gap requires human expert decision/proposal attention.

    Note (§5.2): `in_graph_missing_anchor` ('已入图，缺证据锚点') tracks stored formal items lacking
    verbatim quotes independently and is NEVER mixed into '待专家审定' (`pending_expert_review`).
    """
    if gap.gap_type in ("missing_source_file", "in_graph_missing_anchor"):
        return False
    if gap.gap_type == "owner_registered":
        return gap.confirmation_state not in ("dismissed", "linked_proposal")
    return gap.confirmation_state == "unconfirmed"


def count_actionable_gaps(gaps: list[GapCandidate]) -> int:
    """Count gaps requiring human handling (excludes missing_source_file and in_graph_missing_anchor)."""
    return sum(1 for gap in gaps if is_actionable_gap(gap))


def _resolve_missing_source_package(local_rel: str) -> tuple[str, str]:
    """Derive human-readable reference package label and deterministic slug for a missing local source."""
    norm = local_rel.strip().replace("\\", "/")
    if not norm:
        return "本地标准与规范全文包", "standard_local_fulltext"
    parts = [p for p in norm.split("/") if p]
    if parts and parts[0] in ("来源", "项目交付与补充资料") and len(parts) >= 2:
        label = f"{parts[0]}/{parts[1]}" if parts[0] == "项目交付与补充资料" else parts[1]
    elif len(parts) >= 2:
        label = parts[0]
    else:
        label = "本地原文资料包"
    slug = "".join(
        ch if ch.isalnum() or ch in ("_", "-") else "_"
        for ch in label.replace("/", "__")
    )
    return label, slug.strip("_") or "local_package"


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
    mapping_spec: dict[str, Any] | None = None
    mapping_path = domain_dir / "atlas-v1-mapping.json"
    if mapping_path.is_file():
        try:
            loaded_spec = json.loads(mapping_path.read_text(encoding="utf-8"))
            if isinstance(loaded_spec, dict):
                mapping_spec = loaded_spec
        except (OSError, json.JSONDecodeError):
            mapping_spec = None
    _, primary_modules, _ = classify_bundle_atlas_modules(bundle, mapping_spec=mapping_spec)
    gaps: list[GapCandidate] = []
    seen_ids: set[str] = set()

    # Source 1 (§5.2): Split into two non-overlapping categories:
    # - `pending_expert_review` ("待专家审定"): candidate terms (collapse to 1 domain-level gap when 0 formal terms exist)
    # - `in_graph_missing_anchor` ("已入图，缺证据锚点"): formal (non-skeleton) terms lacking a verbatim_quote anchor
    term_rows: list[tuple[str, BaseOntologyTerm, str, bool]] = []
    formal_count = 0
    candidate_terms: list[BaseOntologyTerm] = []
    for kind, items in (
        ("entity", bundle.entity_types),
        ("relation", bundle.relation_types),
        ("attribute", bundle.properties),
        ("parameter", bundle.parameter_catalog),
    ):
        for term in items:
            if term.lifecycle_status == "deprecated":
                continue
            category = classify_term_adoption(term)
            has_verbatim_anchor = any(
                bool(ev.quote.strip())
                and ev.quote_kind == "verbatim_quote"
                and ev.source_id != "S0"
                for ev in term.evidence
            )
            if category == "formal":
                formal_count += 1
            elif category == "candidate":
                candidate_terms.append(term)
            term_rows.append((kind, term, category, has_verbatim_anchor))

    if formal_count == 0 and candidate_terms:
        sample_statuses = list(
            dict.fromkeys(
                (t.audit_status or t.adoption_status or "设计候选").strip()
                for t in candidate_terms[:10]
                if (t.audit_status or t.adoption_status or "").strip()
            )
        )
        status_desc = "；".join(sample_statuses[:2]) or "设计候选，未专家审定"
        gap_id = f"gap:domain:{bundle.domain_id}:all_candidates"
        domain_gap = GapCandidate(
            gap_id=gap_id,
            domain_id=bundle.domain_id,
            gap_type="pending_expert_review",
            stage=None,
            target_code=bundle.root_code,
            target_name=bundle.domain_name,
            summary=f"{bundle.domain_name} {bundle.version} 全域未经专家审定（共 {len(candidate_terms)} 个候选条目）",
            evidence_detail=(
                f"当前版本正式条目全部处于候选状态（{status_desc}），待领域专家整批审定，不逐条重复列出。"
            ),
        )
        gaps.append(_merge_gap_state(domain_gap, states))
        seen_ids.add(gap_id)
    else:
        for kind, term, category, has_verbatim_anchor in term_rows:
            stages = term_stages.get(term.code, [])
            stage = stages[0] if stages else None
            if category == "candidate":
                gap_id = f"gap:term:{term.code}"
                status_text = term.audit_status or term.adoption_status or "设计候选"
                gap = GapCandidate(
                    gap_id=gap_id,
                    domain_id=bundle.domain_id,
                    gap_type="pending_expert_review",
                    stage=stage,
                    module_id=primary_modules.get(term.code),
                    target_code=term.code,
                    target_name=term.name,
                    summary=f"[{kind}] {term.name} ({term.code})：待专家审定（{status_text}）",
                    evidence_detail=term.source_note or status_text,
                )
                gaps.append(_merge_gap_state(gap, states))
                seen_ids.add(gap_id)
            elif category == "formal" and not has_verbatim_anchor:
                gap_id = f"gap:term:{term.code}"
                has_summary_ev = any(
                    bool(ev.quote.strip()) and ev.source_id != "S0" for ev in term.evidence
                )
                detail_reason = (
                    "已入图正式词项，当前仅有来源摘要或未对齐逐字原文引句"
                    if has_summary_ev
                    else "已入图正式词项，缺少逐字原文证据锚点"
                )
                gap = GapCandidate(
                    gap_id=gap_id,
                    domain_id=bundle.domain_id,
                    gap_type="in_graph_missing_anchor",
                    stage=stage,
                    module_id=primary_modules.get(term.code),
                    target_code=term.code,
                    target_name=term.name,
                    summary=f"[{kind}] {term.name} ({term.code})：{detail_reason}",
                    evidence_detail=term.source_note or term.audit_status or term.adoption_status,
                )
                gaps.append(_merge_gap_state(gap, states))
                seen_ids.add(gap_id)

    missing_by_pkg: dict[tuple[str, str], list[Any]] = {}
    for src in bundle.sources:
        local_rel = (src.local_file or "").strip()
        is_local_marker = local_rel != "" or (src.url or "").strip() == "本地全文"
        if not is_local_marker:
            continue
        exists = bool(local_rel) and (domain_dir / local_rel).exists()
        if not exists:
            pkg_key = _resolve_missing_source_package(local_rel)
            missing_by_pkg.setdefault(pkg_key, []).append(src)

    for (pkg_label, pkg_slug), pkg_sources in sorted(
        missing_by_pkg.items(), key=lambda x: x[0][0]
    ):
        gap_id = f"gap:source_pkg:{pkg_slug}"
        if gap_id in seen_ids:
            pkg_id_suffix = len(seen_ids)
            gap_id = f"{gap_id}_{pkg_id_suffix}"
        preview_refs = [
            f"[{s.id}] {s.name}" + (f" ({s.doi})" if s.doi else "")
            for s in pkg_sources[:5]
        ]
        more_count = max(0, len(pkg_sources) - 5)
        more_note = f" 等共 {len(pkg_sources)} 份" if more_count else ""
        gap = GapCandidate(
            gap_id=gap_id,
            domain_id=bundle.domain_id,
            gap_type="missing_source_file",
            stage=None,
            target_code=None,
            target_name=pkg_label,
            summary=(
                f"参考资料包「{pkg_label}」未随包"
                f"（共 {len(pkg_sources)} 份来源文件，等待 04/05 参考资料包补齐）"
            ),
            evidence_detail=(
                f"等待 04/05 参考资料包交付归档后核验；涉及来源：{'；'.join(preview_refs)}{more_note}"
            ),
        )
        gaps.append(_merge_gap_state(gap, states))
        seen_ids.add(gap_id)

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
                module_id=state.get("module_id"),
                target_code=state.get("target_code"),
                target_name=state.get("target_name") or "",
                summary=state.get("summary") or "(负责人登记缺口)",
                evidence_detail=state.get("evidence_detail") or "",
                confirmation_state=state.get("confirmation_state") or "unconfirmed",
                linked_proposal_id=state.get("linked_proposal_id"),
            )
        )

    return gaps


def read_gap_states_readonly(
    sqlite_path: Path, domain_id: str
) -> dict[str, dict[str, Any]]:
    """Read gap confirmation & owner_registered states from SQLite in read-only URI mode."""
    if not sqlite_path.is_file():
        return {}
    try:
        conn = sqlite3.connect(f"file:{sqlite_path}?mode=ro", uri=True, timeout=5.0)
    except sqlite3.Error:
        return {}
    try:
        cols = {str(r[1]) for r in conn.execute("PRAGMA table_info(gap_states)").fetchall()}
        has_module_id = "module_id" in cols
        select_cols = (
            "gap_id, gap_type, stage, target_code, target_name, "
            "summary, evidence_detail, confirmation_state, linked_proposal_id"
            + (", module_id" if has_module_id else "")
        )
        rows = conn.execute(
            f"SELECT {select_cols} FROM gap_states WHERE domain_id = ?",
            (domain_id,),
        ).fetchall()
        out: dict[str, dict[str, Any]] = {}
        for r in rows:
            out[str(r[0])] = {
                "gap_type": str(r[1] or ""),
                "stage": r[2],
                "module_id": r[9] if has_module_id else None,
                "target_code": r[3],
                "target_name": str(r[4] or ""),
                "summary": str(r[5] or ""),
                "evidence_detail": str(r[6] or ""),
                "confirmation_state": str(r[7] or "unconfirmed"),
                "linked_proposal_id": r[8],
            }
        return out
    except sqlite3.Error:
        return {}
    finally:
        conn.close()
