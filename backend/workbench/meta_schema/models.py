"""Shared Pydantic v2 domain models and Meta-Schema contracts (ADR 0003, 0006, 0007, 0010)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

ProcessStageId = Literal["recipe", "process", "characterize", "quality"]
TermKind = Literal["entity", "relation", "attribute", "parameter"]
LifecycleStatus = Literal["active", "deprecated"]
TermAdoptionCategory = Literal["formal", "skeleton", "candidate", "deprecated"]
DeprecationDecision = Literal["deprecate", "retain"]


class SourceRecord(BaseModel):
    """Authoritative literature, standard, or handbook source registration."""

    id: str
    name: str
    kind: str = "research_article"
    doi: str | None = None
    url: str | None = None
    local_file: str | None = None
    reading_status: str = ""


class EvidenceAnchor(BaseModel):
    """Citation binding a term to a source location and verbatim quote."""

    source_id: str
    location: str = ""
    quote: str = ""
    doi: str | None = None


class BaseOntologyTerm(BaseModel):
    """Common governance, evidence, and exhibit fields shared by ontology terms."""

    code: str
    name: str
    definition: str = ""
    iri: str = ""
    source_note: str = ""
    adoption_status: str = ""
    audit_status: str = ""
    upstream_refs: list[str] = Field(default_factory=list)
    module: str | None = None
    why_needed: str = ""
    evidence: list[EvidenceAnchor] = Field(default_factory=list)
    emmo_refs: list[str] = Field(default_factory=list)
    extensions: list[Any] | dict[str, Any] = Field(default_factory=list)
    display_id: str | None = None
    lifecycle_status: LifecycleStatus = "active"
    replaced_by: str | None = None


def classify_term_adoption(term: BaseOntologyTerm) -> TermAdoptionCategory:
    """Classify an ontology term into controlled adoption category: formal/skeleton/candidate/deprecated."""
    if term.lifecycle_status == "deprecated":
        return "deprecated"
    primary = (term.audit_status or term.adoption_status or "").strip()
    if not primary:
        return "candidate"
    if any(marker in primary for marker in ("候选", "未声明", "待审")):
        return "candidate"
    if any(marker in primary for marker in ("项目公共语义骨架", "项目设计", "共性骨架")):
        return "skeleton"
    return "formal"


class EntityType(BaseOntologyTerm):
    parent: str | None = None


class RelationType(BaseOntologyTerm):
    source: list[str] = Field(default_factory=list)
    target: list[str] = Field(default_factory=list)


class PropertyDef(BaseOntologyTerm):
    owners: list[str] = Field(default_factory=list)
    datatype: str = "xsd:string"


class ParameterDef(BaseOntologyTerm):
    units: list[str] = Field(default_factory=list)
    owners: list[str] = Field(default_factory=list)


class OntologyBundle(BaseModel):
    """Authoritative evidence-rich superset ontology unit for a domain version."""

    bundle_format: Literal["ontology-bundle-1"] = "ontology-bundle-1"
    domain_id: str
    domain_name: str
    version: str
    sha256: str
    root_code: str | None = None
    entity_types: list[EntityType] = Field(default_factory=list)
    relation_types: list[RelationType] = Field(default_factory=list)
    properties: list[PropertyDef] = Field(default_factory=list)
    parameter_catalog: list[ParameterDef] = Field(default_factory=list)
    sources: list[SourceRecord] = Field(default_factory=list)
    emmo: dict[str, Any] = Field(default_factory=dict)
    domain_rules: str = ""
    metadata: dict[str, Any] = Field(default_factory=dict)


class KgOntology1Entity(BaseModel):
    code: str
    name: str
    definition: str
    parent: str | None
    iri: str
    source_note: str
    adoption_status: str
    upstream_refs: list[str]


class KgOntology1Relation(BaseModel):
    code: str
    name: str
    definition: str
    source: list[str]
    target: list[str]
    iri: str
    source_note: str
    adoption_status: str
    upstream_refs: list[str]


class KgOntology1Property(BaseModel):
    code: str
    name: str
    definition: str
    owners: list[str]
    datatype: str
    iri: str
    source_note: str
    adoption_status: str
    upstream_refs: list[str]


class KgOntology1Parameter(BaseModel):
    code: str
    name: str
    definition: str
    units: list[str]
    iri: str
    source_note: str
    adoption_status: str
    upstream_refs: list[str]


class KgOntology1(BaseModel):
    """Standard backward-compatible kg-ontology-1 projection."""

    version: str
    sha256: str
    entity_types: list[KgOntology1Entity]
    relation_types: list[KgOntology1Relation]
    properties: list[KgOntology1Property]
    parameter_catalog: list[KgOntology1Parameter]
    format: Literal["kg-ontology-1"] = "kg-ontology-1"
    domain: str


class StageRule(BaseModel):
    stage: ProcessStageId
    modules: list[str] = Field(default_factory=list)
    ancestor_codes: list[str] = Field(default_factory=list)
    explicit_codes: list[str] = Field(default_factory=list)
    name_keywords: list[str] = Field(default_factory=list)


class StageMappingSpec(BaseModel):
    domain_id: str
    shared_foundation_modules: list[str] = Field(default_factory=list)
    shared_foundation_codes: list[str] = Field(default_factory=list)
    rules: list[StageRule] = Field(default_factory=list)


class MaturityCell(BaseModel):
    domain_id: str
    stage: ProcessStageId
    level: Literal[0, 1, 2, 3] | None = None
    source_kind: Literal["seed_demo", "rule_derived", "owner_confirmed"] = "seed_demo"
    note: str = ""
    evidence_refs: list[str] = Field(default_factory=list)
    updated_by: str = ""
    updated_at: str = ""


class GapCandidate(BaseModel):
    gap_id: str
    domain_id: str
    gap_type: Literal[
        "candidate_or_missing_quote",
        "missing_source_file",
        "historical_unconfirmed",
        "owner_registered",
    ]
    stage: ProcessStageId | None = None
    target_code: str | None = None
    target_name: str = ""
    summary: str
    evidence_detail: str = ""
    confirmation_state: Literal[
        "unconfirmed",
        "owner_confirmed",
        "dismissed",
        "linked_proposal",
    ] = "unconfirmed"
    linked_proposal_id: str | None = None


class ChangeProposal(BaseModel):
    proposal_id: str
    domain_id: str
    baseline_version: str
    target_code: str | None = None
    stage: ProcessStageId | None = None
    gap_id: str | None = None
    title: str
    rationale: str
    proposed_change: dict[str, Any] = Field(default_factory=dict)
    status: Literal["open", "linked_draft", "resolved", "rejected"] = "open"
    proposed_by: str = ""
    created_at: str = ""
    review_comment: str = ""


class PatchEntry(BaseModel):
    kind: TermKind
    op: Literal["add", "modify", "deprecate", "delete"]
    code: str
    before: dict[str, Any] | None = None
    after: dict[str, Any] | None = None
    changed_fields: list[str] = Field(default_factory=list)


class OntologyPatch(BaseModel):
    domain_id: str
    baseline_version: str
    import_mode: Literal["subgraph_upsert", "full_snapshot"] = "subgraph_upsert"
    entries: list[PatchEntry] = Field(default_factory=list)
    added_sources: list[SourceRecord] = Field(default_factory=list)
    updated_domain_rules: str | None = None
    pending_deprecations: list[str] = Field(default_factory=list)
    unmatched_baseline_codes: list[str] = Field(default_factory=list)


class GateIssue(BaseModel):
    rule_id: str
    severity: Literal["error", "warning"]
    code: str | None = None
    message: str
    details: dict[str, Any] = Field(default_factory=dict)


class GateReport(BaseModel):
    passed: bool
    checked_at: str
    baseline_version: str
    error_count: int
    warning_count: int
    errors: list[GateIssue] = Field(default_factory=list)
    warnings: list[GateIssue] = Field(default_factory=list)


class TextToGraphSample(BaseModel):
    doi: str
    location: str
    quote: str
    triples: list[list[str]]
    parameters: list[str] = Field(default_factory=list)


class TopicDraftBundle(BaseModel):
    draft_id: str
    domain_id: str
    title: str
    topic_description: str = ""
    baseline_version: str
    baseline_sha256: str = ""
    draft_label: str = "V0.1"
    status: Literal[
        "draft_for_audit",
        "approved_released",
        "rejected",
        "needs_rebase",
    ] = "draft_for_audit"
    generation_mode: Literal["imported_bundle", "existing_asset", "manual_patch"] = (
        "imported_bundle"
    )
    import_mode: Literal["subgraph_upsert", "full_snapshot"] = "subgraph_upsert"
    degradation_notice: str = ""
    proposed_by: str = ""
    created_at: str = ""
    upserts: dict[str, list[dict[str, Any]]] = Field(default_factory=dict)
    deprecate: list[dict[str, str | None]] = Field(default_factory=list)
    deprecation_decisions: dict[str, DeprecationDecision] = Field(default_factory=dict)
    explicit_deletes: list[str] = Field(default_factory=list)
    sources: list[SourceRecord] = Field(default_factory=list)
    text_samples: list[TextToGraphSample] = Field(default_factory=list)
    domain_rules: str | None = None
    review_comment: str = ""
    reviewed_by: str | None = None
    reviewed_at: str | None = None
    released_version: str | None = None


class RebaseConflict(BaseModel):
    code: str
    field: str
    base_value: Any = None
    head_value: Any = None
    draft_value: Any = None
    reason: str = ""


class RebaseResult(BaseModel):
    success: bool
    conflicts: list[RebaseConflict] = Field(default_factory=list)
    updated_draft: TopicDraftBundle | None = None
    patch: OntologyPatch | None = None
    merged_bundle: OntologyBundle | None = None
    gate_report: GateReport | None = None
