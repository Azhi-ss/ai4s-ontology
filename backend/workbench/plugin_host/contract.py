"""Plugin Host contracts (TopicSpec, PluginImportResult, PluginExecutor Protocol)."""

from __future__ import annotations

from typing import Any, Literal, Protocol

from pydantic import BaseModel, Field

from workbench.meta_schema.models import (
    GateReport,
    OntologyBundle,
    OntologyPatch,
    TopicDraftBundle,
)


class TopicSpec(BaseModel):
    """Input contract specifying a topic extraction or drafting task."""

    topic_id: str
    domain_id: str
    title: str
    description: str = ""
    baseline_version: str
    source_ids: list[str] = Field(default_factory=list)
    import_mode: Literal["subgraph_upsert", "full_snapshot"] = "subgraph_upsert"
    metadata: dict[str, Any] = Field(default_factory=dict)


class DraftImportOptions(BaseModel):
    """Bundled options controlling draft import semantics and metadata overrides."""

    import_mode: Literal["subgraph_upsert", "full_snapshot"] | None = None
    draft_id: str | None = None
    title: str | None = None
    draft_label: str | None = None
    baseline_version: str | None = None
    domain_name: str | None = None
    generation_mode: Literal[
        "imported_bundle", "existing_asset", "manual_patch", "online_extraction"
    ] | None = None
    auto_review: dict[str, Any] | None = None
    source_session_id: str | None = None


class PluginImportResult(BaseModel):
    """Output contract returned after importing and gating a TopicDraftBundle."""

    draft: TopicDraftBundle
    patch: OntologyPatch
    gate_report: GateReport
    merged_counts: dict[str, int] = Field(default_factory=dict)


class PluginExecutor(Protocol):
    """Abstract protocol for future asynchronous extraction/drafting skill runners (ZIP02)."""

    def execute(
        self,
        spec: TopicSpec,
        baseline: OntologyBundle,
        domain_rules: str = "",
    ) -> TopicDraftBundle:
        """Generate a TopicDraftBundle locked to the given baseline bundle."""
        ...
