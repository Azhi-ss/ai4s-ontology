"""Declarative stage mapping and factual gap extraction facade (ADR 0007)."""

from __future__ import annotations

from workbench.meta_schema.stage_gaps import (
    ALL_STAGES,
    build_entity_ancestor_chains,
    count_actionable_gaps,
    extract_factual_gaps,
    is_actionable_gap,
    resolve_term_stages,
)

__all__ = [
    "ALL_STAGES",
    "build_entity_ancestor_chains",
    "count_actionable_gaps",
    "extract_factual_gaps",
    "is_actionable_gap",
    "resolve_term_stages",
]
