"""Deterministic structural validation gate for OntologyPatch and OntologyBundle (ADR 0004, 0006, 0010)."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Iterable

from workbench.meta_schema.models import (
    BaseOntologyTerm,
    GateIssue,
    GateReport,
    OntologyBundle,
    OntologyPatch,
    TermKind,
    classify_term_adoption,
)


def iter_bundle_terms(bundle: OntologyBundle) -> Iterable[tuple[TermKind, BaseOntologyTerm]]:
    """Yield `(kind, term)` across all four term collections in an OntologyBundle."""
    for entity in bundle.entity_types:
        yield "entity", entity
    for relation in bundle.relation_types:
        yield "relation", relation
    for prop in bundle.properties:
        yield "attribute", prop
    for param in bundle.parameter_catalog:
        yield "parameter", param


    # Classification uses controlled TermAdoptionCategory from models.py


def evaluate_structural_gate(
    baseline: OntologyBundle | None,
    patch: OntologyPatch,
    merged: OntologyBundle,
    historical_codes: dict[str, tuple[str, str]] | None = None,
) -> GateReport:
    """Run all 6 deterministic structural gate checks and return a structured GateReport."""
    issues: list[GateIssue] = []

    def add_error(rule_id: str, message: str, code: str | None = None, **details: object) -> None:
        issues.append(
            GateIssue(
                rule_id=rule_id,
                severity="error",
                code=code,
                message=message,
                details=dict(details),
            )
        )

    def add_warning(rule_id: str, message: str, code: str | None = None, **details: object) -> None:
        issues.append(
            GateIssue(
                rule_id=rule_id,
                severity="warning",
                code=code,
                message=message,
                details=dict(details),
            )
        )

    touched_upserts = {entry.code for entry in patch.entries if entry.op in ("add", "modify")}

    # ------------------------------------------------------------------
    # R1_GLOBAL_CODE_UNIQUENESS
    # ------------------------------------------------------------------
    seen_codes: dict[str, TermKind] = {}
    seen_iris: dict[str, str] = {}
    for kind, term in iter_bundle_terms(merged):
        if term.code in seen_codes:
            add_error(
                "R1_GLOBAL_CODE_UNIQUENESS",
                f"Duplicate code '{term.code}' across collections ({seen_codes[term.code]} and {kind}).",
                code=term.code,
                existing_kind=seen_codes[term.code],
                duplicate_kind=kind,
            )
        else:
            seen_codes[term.code] = kind

        norm_iri = (term.iri or "").strip()
        if norm_iri:
            if norm_iri in seen_iris and seen_iris[norm_iri] != term.code:
                add_error(
                    "R1_GLOBAL_CODE_UNIQUENESS",
                    f"Duplicate IRI '{norm_iri}' shared by '{seen_iris[norm_iri]}' and '{term.code}'.",
                    code=term.code,
                    duplicate_iri=norm_iri,
                    existing_code=seen_iris[norm_iri],
                )
            else:
                seen_iris[norm_iri] = term.code

    baseline_code_set: set[str] = set()
    immutable_registry: dict[str, tuple[str, str]] = {}
    if baseline is not None:
        for b_kind, b_term in iter_bundle_terms(baseline):
            baseline_code_set.add(b_term.code)
            immutable_registry[b_term.code] = (b_kind, b_term.iri)
    if historical_codes:
        immutable_registry.update(historical_codes)

    historical_iris: dict[str, str] = {}
    for h_code, (_h_kind, h_iri) in immutable_registry.items():
        if (h_iri or "").strip():
            historical_iris.setdefault(h_iri.strip(), h_code)

    for kind, term in iter_bundle_terms(merged):
        norm_iri = (term.iri or "").strip()
        if norm_iri and norm_iri in historical_iris and historical_iris[norm_iri] != term.code:
            add_error(
                "R1_GLOBAL_CODE_UNIQUENESS",
                f"IRI '{norm_iri}' already belongs to historical code '{historical_iris[norm_iri]}' and cannot be reused by '{term.code}'.",
                code=term.code,
                historical_code=historical_iris[norm_iri],
                reused_iri=norm_iri,
            )

        if term.code in immutable_registry:
            hist_kind, hist_iri = immutable_registry[term.code]
            if baseline is not None and term.code not in baseline_code_set:
                add_error(
                    "R1_GLOBAL_CODE_UNIQUENESS",
                    f"Code '{term.code}' was previously deleted from an earlier release and cannot be reused.",
                    code=term.code,
                )
            if hist_kind != kind:
                add_error(
                    "R1_GLOBAL_CODE_UNIQUENESS",
                    f"Code '{term.code}' cannot change semantic kind from '{hist_kind}' to '{kind}'.",
                    code=term.code,
                    historical_kind=hist_kind,
                    new_kind=kind,
                )
            if hist_iri and term.iri != hist_iri:
                add_error(
                    "R1_GLOBAL_CODE_UNIQUENESS",
                    f"Published IRI for code '{term.code}' is immutable ('{hist_iri}' != '{term.iri}').",
                    code=term.code,
                    historical_iri=hist_iri,
                    new_iri=term.iri,
                )

    # ------------------------------------------------------------------
    # R2_REFERENCE_CLOSURE
    # ------------------------------------------------------------------
    all_entity_codes = {e.code for e in merged.entity_types}
    active_by_kind: dict[TermKind, set[str]] = {
        "entity": {e.code for e in merged.entity_types if e.lifecycle_status != "deprecated"},
        "relation": {r.code for r in merged.relation_types if r.lifecycle_status != "deprecated"},
        "attribute": {p.code for p in merged.properties if p.lifecycle_status != "deprecated"},
        "parameter": {p.code for p in merged.parameter_catalog if p.lifecycle_status != "deprecated"},
    }
    source_ids = {s.id for s in merged.sources}

    for entity in merged.entity_types:
        if entity.parent and entity.parent not in all_entity_codes:
            add_error(
                "R2_REFERENCE_CLOSURE",
                f"Entity '{entity.code}' references missing parent '{entity.parent}'.",
                code=entity.code,
                missing_ref=entity.parent,
                field="parent",
            )

    for relation in merged.relation_types:
        for src in relation.source:
            if src not in all_entity_codes:
                add_error(
                    "R2_REFERENCE_CLOSURE",
                    f"Relation '{relation.code}' source '{src}' does not exist in entity_types.",
                    code=relation.code,
                    missing_ref=src,
                    field="source",
                )
        for tgt in relation.target:
            if tgt not in all_entity_codes:
                add_error(
                    "R2_REFERENCE_CLOSURE",
                    f"Relation '{relation.code}' target '{tgt}' does not exist in entity_types.",
                    code=relation.code,
                    missing_ref=tgt,
                    field="target",
                )

    for prop in merged.properties:
        for owner in prop.owners:
            if owner not in all_entity_codes:
                add_error(
                    "R2_REFERENCE_CLOSURE",
                    f"Property '{prop.code}' owner '{owner}' does not exist in entity_types.",
                    code=prop.code,
                    missing_ref=owner,
                    field="owners",
                )

    for param in merged.parameter_catalog:
        for owner in param.owners:
            if owner not in all_entity_codes:
                add_error(
                    "R2_REFERENCE_CLOSURE",
                    f"Parameter '{param.code}' owner '{owner}' does not exist in entity_types.",
                    code=param.code,
                    missing_ref=owner,
                    field="owners",
                )

    for kind, term in iter_bundle_terms(merged):
        if term.replaced_by and term.replaced_by not in active_by_kind[kind]:
            add_error(
                "R2_REFERENCE_CLOSURE",
                f"Term '{term.code}' replaced_by '{term.replaced_by}' must reference an active {kind}.",
                code=term.code,
                missing_ref=term.replaced_by,
                field="replaced_by",
            )
        if term.code in touched_upserts and merged.sources:
            for anchor in term.evidence:
                if anchor.source_id not in source_ids:
                    add_error(
                        "R2_REFERENCE_CLOSURE",
                        f"Term '{term.code}' evidence references unknown source_id '{anchor.source_id}'.",
                        code=term.code,
                        missing_ref=anchor.source_id,
                        field="evidence",
                    )

    # ------------------------------------------------------------------
    # R3_INHERITANCE_DAG
    # ------------------------------------------------------------------
    parent_map: dict[str, str | None] = {}
    for entity in merged.entity_types:
        parent_map.setdefault(entity.code, entity.parent)

    state: dict[str, int] = {}  # 0=unvisited, 1=visiting, 2=visited
    reported_cycles: set[tuple[str, ...]] = set()

    for start_code in parent_map:
        if state.get(start_code, 0) != 0:
            continue
        path: list[str] = []
        path_index: dict[str, int] = {}
        curr: str | None = start_code
        while curr is not None and curr in parent_map:
            curr_state = state.get(curr, 0)
            if curr_state == 2:
                break
            if curr_state == 1:
                idx = path_index[curr]
                cycle_nodes = path[idx:] + [curr]
                canonical_key = tuple(sorted(set(cycle_nodes[:-1])))
                if canonical_key not in reported_cycles:
                    reported_cycles.add(canonical_key)
                    add_error(
                        "R3_INHERITANCE_DAG",
                        f"Inheritance cycle detected: {' -> '.join(cycle_nodes)}.",
                        code=curr,
                        cycle=cycle_nodes,
                    )
                break
            state[curr] = 1
            path_index[curr] = len(path)
            path.append(curr)
            curr = parent_map.get(curr)
        for node in path:
            state[node] = 2

    # ------------------------------------------------------------------
    # R4_ENDPOINT_AND_VALUE_CONSTRAINTS
    # ------------------------------------------------------------------
    active_entity_codes = active_by_kind["entity"]
    total_active_entities = len(active_entity_codes)

    for relation in merged.relation_types:
        if relation.lifecycle_status == "deprecated":
            continue
        if not relation.source or not relation.target:
            add_error(
                "R4_ENDPOINT_AND_VALUE_CONSTRAINTS",
                f"Relation '{relation.code}' must declare non-empty source and target endpoints.",
                code=relation.code,
            )
            continue
        if total_active_entities >= 2:
            for side, endpoints in (("source", relation.source), ("target", relation.target)):
                ratio = len(set(endpoints) & active_entity_codes) / total_active_entities
                if ratio >= 1.0:
                    add_error(
                        "R4_ENDPOINT_AND_VALUE_CONSTRAINTS",
                        f"Relation '{relation.code}' {side} covers 100% of active entities (wildcard forbidden).",
                        code=relation.code,
                        side=side,
                        coverage=ratio,
                    )
                elif total_active_entities >= 5 and ratio > 0.8:
                    add_warning(
                        "R4_ENDPOINT_AND_VALUE_CONSTRAINTS",
                        f"Relation '{relation.code}' {side} covers {ratio:.0%} of active entities (>80%).",
                        code=relation.code,
                        side=side,
                        coverage=ratio,
                    )

    for prop in merged.properties:
        if prop.lifecycle_status == "deprecated":
            continue
        if not prop.owners:
            add_error(
                "R4_ENDPOINT_AND_VALUE_CONSTRAINTS",
                f"Property '{prop.code}' must specify at least one owner entity.",
                code=prop.code,
            )
        if not (prop.datatype or "").strip():
            add_error(
                "R4_ENDPOINT_AND_VALUE_CONSTRAINTS",
                f"Property '{prop.code}' must specify a non-empty datatype.",
                code=prop.code,
            )

    for param in merged.parameter_catalog:
        if param.lifecycle_status == "deprecated":
            continue
        if not param.units:
            add_error(
                "R4_ENDPOINT_AND_VALUE_CONSTRAINTS",
                f"Parameter '{param.code}' must specify non-empty units.",
                code=param.code,
            )

    # ------------------------------------------------------------------
    # R5_EVIDENCE_COMPLETENESS
    # ------------------------------------------------------------------
    for _kind, term in iter_bundle_terms(merged):
        if term.lifecycle_status == "deprecated":
            continue
        has_evidence = bool(term.evidence) or bool((term.source_note or "").strip())
        if has_evidence:
            continue
        category = classify_term_adoption(term)
        if category == "formal":
            if term.code in touched_upserts or (baseline is None and not patch.entries):
                add_error(
                    "R5_EVIDENCE_COMPLETENESS",
                    f"Formal term '{term.code}' is missing both evidence anchors and source_note.",
                    code=term.code,
                )
            else:
                add_warning(
                    "R5_EVIDENCE_COMPLETENESS",
                    f"Existing formal term '{term.code}' lacks evidence anchors and source_note.",
                    code=term.code,
                )
        elif category == "candidate":
            add_warning(
                "R5_EVIDENCE_COMPLETENESS",
                f"Candidate term '{term.code}' lacks evidence anchors and source_note.",
                code=term.code,
            )

    # ------------------------------------------------------------------
    # R6_SOFT_DEPRECATION_ISOLATION
    # ------------------------------------------------------------------
    if patch.pending_deprecations:
        sample = ", ".join(patch.pending_deprecations[:5])
        suffix = "..." if len(patch.pending_deprecations) > 5 else ""
        add_error(
            "R6_SOFT_DEPRECATION_ISOLATION",
            (
                f"Full snapshot reconciliation has {len(patch.pending_deprecations)} unconfirmed "
                f"deprecation candidate(s) ({sample}{suffix}); owner must approve or retain each item before release."
            ),
            code=patch.pending_deprecations[0],
            pending_count=len(patch.pending_deprecations),
        )
    if baseline is not None:
        baseline_codes = {term.code for _k, term in iter_bundle_terms(baseline)}
        for entry in patch.entries:
            if entry.op == "delete" and entry.code in baseline_codes:
                add_error(
                    "R6_SOFT_DEPRECATION_ISOLATION",
                    f"Published code '{entry.code}' cannot be physically deleted; mark lifecycle_status='deprecated'.",
                    code=entry.code,
                )

    deprecated_codes = {
        term.code for _k, term in iter_bundle_terms(merged) if term.lifecycle_status == "deprecated"
    }
    if deprecated_codes:
        for entity in merged.entity_types:
            if entity.lifecycle_status != "deprecated" and entity.parent in deprecated_codes:
                add_error(
                    "R6_SOFT_DEPRECATION_ISOLATION",
                    f"Active entity '{entity.code}' cannot inherit from deprecated parent '{entity.parent}'.",
                    code=entity.code,
                    deprecated_ref=entity.parent,
                )
        for relation in merged.relation_types:
            if relation.lifecycle_status != "deprecated":
                for ref in (*relation.source, *relation.target):
                    if ref in deprecated_codes:
                        add_error(
                            "R6_SOFT_DEPRECATION_ISOLATION",
                            f"Active relation '{relation.code}' cannot reference deprecated entity '{ref}'.",
                            code=relation.code,
                            deprecated_ref=ref,
                        )
        for prop in merged.properties:
            if prop.lifecycle_status != "deprecated":
                for owner in prop.owners:
                    if owner in deprecated_codes:
                        add_error(
                            "R6_SOFT_DEPRECATION_ISOLATION",
                            f"Active property '{prop.code}' cannot reference deprecated owner '{owner}'.",
                            code=prop.code,
                            deprecated_ref=owner,
                        )
        for param in merged.parameter_catalog:
            if param.lifecycle_status != "deprecated":
                for owner in param.owners:
                    if owner in deprecated_codes:
                        add_error(
                            "R6_SOFT_DEPRECATION_ISOLATION",
                            f"Active parameter '{param.code}' cannot reference deprecated owner '{owner}'.",
                            code=param.code,
                            deprecated_ref=owner,
                        )

    errors = [issue for issue in issues if issue.severity == "error"]
    warnings = [issue for issue in issues if issue.severity == "warning"]

    return GateReport(
        passed=len(errors) == 0,
        checked_at=datetime.now(timezone.utc).isoformat(),
        baseline_version=patch.baseline_version or (baseline.version if baseline else ""),
        error_count=len(errors),
        warning_count=len(warnings),
        errors=errors,
        warnings=warnings,
    )
