"""Shared Pydantic v2 domain models and Meta-Schema contracts (ADR 0003, 0006, 0007, 0010, 0011–0014)."""

from __future__ import annotations

import hashlib
import re
from typing import Any, Literal, Protocol, runtime_checkable

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, field_validator, model_validator

ProcessStageId = Literal["recipe", "process", "characterize", "quality"]
TermKind = Literal["entity", "relation", "attribute", "parameter"]
LifecycleStatus = Literal["active", "deprecated"]
TermAdoptionCategory = Literal["formal", "skeleton", "candidate", "deprecated"]
DeprecationDecision = Literal["deprecate", "retain"]
QuoteKind = Literal["verbatim_quote", "source_summary"]
InclusionStatus = Literal["included", "excluded_pending_review"]
ManifestSourceKind = Literal[
    "research_article",
    "standard",
    "handbook",
    "industrial_doc",
    "interview",
    "project_design",
]
GapType = Literal[
    "in_graph_missing_anchor",
    "pending_expert_review",
    "missing_source_file",
    "historical_unconfirmed",
    "owner_registered",
]

# ---------------------------------------------------------------------------
# EXTRACTION-SPEC §2.1 & §2.3 (D1–D6) Contract Constants & Helpers
# ---------------------------------------------------------------------------

CODE_PATTERN = re.compile(r"^[A-Za-z][A-Za-z0-9_]{1,79}$")
IRI_PATTERN = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:[^\s]+$")
ENUM_DATATYPE_PATTERN = re.compile(r"^enum:[^|,]+([|,][^|,]+)+$")

ALLOWED_DATATYPES: frozenset[str] = frozenset(
    {
        "xsd:string",
        "xsd:boolean",
        "xsd:integer",
        "xsd:decimal",
        "xsd:dateTime",
        "xsd:date",
        "xsd:anyURI",
        "xsd:gYear",
        "rdf:langString",
        "controlled-code",
    }
)

MAX_BUNDLE_BYTES = 2_000_000
MAX_GROUP_ITEMS = 1500
MAX_DOMAIN_LEN = 100
MAX_VERSION_LEN = 100
MAX_CODE_LEN = 80
MIN_CODE_LEN = 2
MAX_NAME_LEN = 100
MAX_DEFINITION_LEN = 2000
MAX_IRI_LEN = 1000
MAX_SOURCE_NOTE_LEN = 2000
MAX_UPSTREAM_REFS_JSON_LEN = 20000
MAX_EXTRACTION_RULES_LEN = 8000
MAX_DATATYPE_LEN = 500
MIN_UNITS_COUNT = 1
MAX_UNITS_COUNT = 20
MAX_UNIT_LEN = 50


def default_project_iri(domain: str, code: str) -> str:
    """Deterministically generate contract project URN when term `iri` is omitted (D4, §2.1)."""
    prefix16 = hashlib.sha256((domain or "").strip().encode("utf-8")).hexdigest()[:16]
    return f"urn:kg:import:{prefix16}:{code}"


def is_valid_code(code: str) -> bool:
    """Return True iff `code` satisfies 2..80 chars `^[A-Za-z][A-Za-z0-9_]{1,79}$` (D1)."""
    return isinstance(code, str) and bool(CODE_PATTERN.fullmatch(code))


def is_valid_iri(iri: str) -> bool:
    """Return True iff `iri` satisfies `<=1000` chars URI syntax (D4)."""
    return (
        isinstance(iri, str)
        and 0 < len(iri) <= MAX_IRI_LEN
        and bool(IRI_PATTERN.fullmatch(iri))
    )


def is_valid_datatype(datatype: str) -> bool:
    """Return True iff `datatype` is one of 10 controlled literals or multi-value `enum:A|B` <=500 chars (D5)."""
    if not isinstance(datatype, str):
        return False
    if not datatype or len(datatype) > MAX_DATATYPE_LEN:
        return False
    return datatype in ALLOWED_DATATYPES or bool(ENUM_DATATYPE_PATTERN.fullmatch(datatype))


def is_valid_units(units: list[str]) -> bool:
    """Return True iff `units` has 1..20 non-empty strings each <=50 chars without `enum:` prefix (D6, G07)."""
    if not isinstance(units, list) or not (MIN_UNITS_COUNT <= len(units) <= MAX_UNITS_COUNT):
        return False
    return all(
        isinstance(u, str)
        and bool(u.strip())
        and len(u) <= MAX_UNIT_LEN
        and not u.strip().lower().startswith("enum:")
        for u in units
    )


class SourceRecord(BaseModel):
    """Authoritative literature, standard, or handbook source registration (D9, §3.2)."""

    id: str
    name: str
    kind: str = "research_article"
    doi: str | None = None
    url: str | None = None
    local_file: str | None = None
    reading_status: str = ""
    code_number: str = ""
    sha256: str | None = None
    inclusion_status: InclusionStatus | None = None
    exclusion_reason: str | None = None
    corpus_rel_path: str | None = None
    pdf_rel_path: str | None = None
    parsed_rel_path: str | None = None


class EvidenceAnchor(BaseModel):
    """Citation binding a term to a source location, quote, modeling reason, and quote kind (§4.1, D9)."""

    model_config = ConfigDict(populate_by_name=True)

    source_id: str
    location: str = ""
    quote: str = ""
    modeling_reason: str = Field(
        default="",
        validation_alias=AliasChoices("modeling_reason", "role"),
    )
    quote_kind: QuoteKind = "verbatim_quote"
    doi: str | None = None

    @property
    def role(self) -> str:
        """Backward-compatible alias for `modeling_reason` (§4.1)."""
        return self.modeling_reason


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
    low = primary.lower()
    if low == "deprecated" or "废弃" in primary:
        return "deprecated"
    if (
        low in ("candidate", "pending_expert_review", "draft")
        or "candidate" in low
        or any(marker in primary for marker in ("候选", "未声明", "待审", "待专家审定"))
    ):
        return "candidate"
    if (
        low in ("skeleton", "shared_skeleton")
        or "skeleton" in low
        or any(marker in primary for marker in ("项目公共语义骨架", "项目设计", "共性骨架"))
    ):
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
    parent: str | None = None
    iri: str = ""
    source_note: str = ""
    adoption_status: str = ""
    upstream_refs: list[str] = Field(default_factory=list)
    module: str | None = None


class KgOntology1Relation(BaseModel):
    code: str
    name: str
    definition: str
    source: list[str]
    target: list[str]
    iri: str = ""
    source_note: str = ""
    adoption_status: str = ""
    upstream_refs: list[str] = Field(default_factory=list)
    module: str | None = None


class KgOntology1Property(BaseModel):
    code: str
    name: str
    definition: str
    owners: list[str]
    datatype: str
    iri: str = ""
    source_note: str = ""
    adoption_status: str = ""
    upstream_refs: list[str] = Field(default_factory=list)
    module: str | None = None


class KgOntology1Parameter(BaseModel):
    code: str
    name: str
    definition: str
    units: list[str]
    iri: str = ""
    source_note: str = ""
    adoption_status: str = ""
    upstream_refs: list[str] = Field(default_factory=list)
    module: str | None = None


class KgOntology1(BaseModel):
    """Standard backward-compatible kg-ontology-1 projection (D7, §2.1)."""

    version: str
    sha256: str = ""
    entity_types: list[KgOntology1Entity]
    relation_types: list[KgOntology1Relation] = Field(default_factory=list)
    properties: list[KgOntology1Property] = Field(default_factory=list)
    parameter_catalog: list[KgOntology1Parameter] = Field(default_factory=list)
    format: Literal["kg-ontology-1"] = "kg-ontology-1"
    domain: str
    extraction_rules: str | None = None


# ---------------------------------------------------------------------------
# modeling-notes.json & Literature Alignment Manifest Contracts (§2.2, §3.2)
# ---------------------------------------------------------------------------


class DimensionMappingEntry(BaseModel):
    source_id: str = ""
    location: str = ""
    dimension: str = ""
    values: list[str] = Field(default_factory=list)
    representation: str = ""
    target_code: str = ""
    reason: str = ""


class ModelingNoteTermEntry(BaseModel):
    reason: str = ""
    status: str = ""
    source_kind: str = ""
    evidence: list[dict[str, Any]] = Field(default_factory=list)


class ModelingNotes(BaseModel):
    """Contract model for `modeling-notes.json` (§2.2, D8)."""

    scope: str = ""
    competency_questions: list[str] = Field(default_factory=list)
    sources: list[dict[str, Any]] = Field(default_factory=list)
    dimension_mapping: list[DimensionMappingEntry] = Field(default_factory=list)
    terms: dict[str, ModelingNoteTermEntry] = Field(default_factory=dict)
    open_questions: list[str] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)
    validation: dict[str, Any] | None = None


class LiteratureManifestEntry(BaseModel):
    """Domain-level literature alignment record (§3.2)."""

    source_id: str
    code_number: str
    doi: str | None = None
    inclusion_status: InclusionStatus
    exclusion_reason: str | None = None
    sha256: str
    corpus_rel_path: str
    pdf_rel_path: str | None = None
    parsed_rel_path: str | None = None
    title: str
    kind: ManifestSourceKind
    reading_status: str
    readable: bool = True
    unreadable_reason: str | None = None
    alias_source_ids: list[str] = Field(default_factory=list)

    @field_validator("sha256")
    @classmethod
    def _validate_sha256(cls, val: str) -> str:
        if not re.fullmatch(r"[0-9a-f]{64}", val):
            raise ValueError("sha256 must be a 64-character lowercase hexadecimal string")
        return val

    @model_validator(mode="after")
    def _validate_inclusion_constraints(self) -> LiteratureManifestEntry:
        if self.inclusion_status == "excluded_pending_review":
            if not (self.exclusion_reason or "").strip():
                raise ValueError(
                    "exclusion_reason is required when inclusion_status == 'excluded_pending_review'"
                )
            if self.parsed_rel_path is not None:
                raise ValueError(
                    "parsed_rel_path must be None when inclusion_status == 'excluded_pending_review'"
                )
        return self


class UnalignedSourceEntry(BaseModel):
    """Record for a bundle source that could not be deterministically aligned to a corpus file."""

    source_id: str
    code_number: str
    doi: str | None = None
    title: str
    kind: str
    original_local_file: str | None = None
    reason: str


class LiteratureAlignmentManifest(BaseModel):
    """Domain literature alignment manifest persisted in data repo (§3.2)."""

    domain_id: str
    baseline_version: str
    generated_at: str
    summary: dict[str, int] = Field(default_factory=dict)
    entries: list[LiteratureManifestEntry] = Field(default_factory=list)
    unaligned_sources: list[UnalignedSourceEntry] = Field(default_factory=list)

    def entry_by_source_id_map(self) -> dict[str, LiteratureManifestEntry]:
        """Index manifest entries by primary `source_id` and `alias_source_ids`."""
        by_sid: dict[str, LiteratureManifestEntry] = {}
        for entry in self.entries:
            by_sid[entry.source_id] = entry
            for alias_id in entry.alias_source_ids:
                by_sid.setdefault(alias_id, entry)
        return by_sid

    def find_entry(
        self,
        *,
        source_id: str = "",
        doi: str | None = None,
        local_file: str | None = None,
        code_number: str | None = None,
        inclusion_status: InclusionStatus | None = None,
    ) -> LiteratureManifestEntry | None:
        """Return matching manifest entry by ID, normalized DOI, filename, or code_number."""
        sid = (source_id or "").strip()
        norm_doi = (doi or "").strip().lower()
        for prefix in (
            "https://doi.org/",
            "http://doi.org/",
            "https://dx.doi.org/",
            "http://dx.doi.org/",
            "doi:",
        ):
            if norm_doi.startswith(prefix):
                norm_doi = norm_doi[len(prefix) :].strip()
                break
        lf_name = (
            (local_file or "").replace("\\", "/").strip().rsplit("/", 1)[-1].lower()
            if local_file
            else ""
        )
        code_clean = (code_number or "").strip().lower()

        for entry in self.entries:
            if inclusion_status is not None and entry.inclusion_status != inclusion_status:
                continue
            if sid and (sid == entry.source_id or sid in entry.alias_source_ids):
                return entry
            if norm_doi and entry.doi and entry.doi.strip().lower() == norm_doi:
                return entry
            if code_clean and entry.code_number.strip().lower() == code_clean:
                return entry
            if lf_name:
                corpus_fname = entry.corpus_rel_path.replace("\\", "/").rsplit("/", 1)[-1].lower()
                if lf_name == corpus_fname or lf_name == entry.code_number.strip().lower():
                    return entry
        return None

    def find_excluded_entry(
        self,
        *,
        source_id: str = "",
        doi: str | None = None,
        local_file: str | None = None,
        code_number: str | None = None,
    ) -> LiteratureManifestEntry | None:
        """Return matching `excluded_pending_review` entry by ID, normalized DOI, filename, or code_number."""
        return self.find_entry(
            source_id=source_id,
            doi=doi,
            local_file=local_file,
            code_number=code_number,
            inclusion_status="excluded_pending_review",
        )


# ---------------------------------------------------------------------------
# Stage Mapping, Maturity, Split Gaps (§5.2), Governance & Gate Report
# ---------------------------------------------------------------------------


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
    gap_type: GapType
    stage: ProcessStageId | None = None
    module_id: str | None = None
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

    @field_validator("gap_type", mode="before")
    @classmethod
    def _normalize_legacy_gap_type(cls, val: Any) -> Any:
        if val == "candidate_or_missing_quote":
            return "pending_expert_review"
        return val


class ChangeProposal(BaseModel):
    proposal_id: str
    domain_id: str
    baseline_version: str
    target_code: str | None = None
    stage: ProcessStageId | None = None
    module_id: str | None = None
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
    downgraded_codes: list[str] = Field(default_factory=list)


class SemanticReviewIssue(BaseModel):
    """Advisory finding returned by the independent LLM semantic reviewer (G11)."""

    code: str | None = None
    message: str
    review_status: str = "待人工复核"
    details: dict[str, Any] = Field(default_factory=dict)


@runtime_checkable
class SemanticReviewer(Protocol):
    """Reserved Phase-3 interface for G11 independent LLM semantic review (§7 G11)."""

    def review(
        self,
        baseline: OntologyBundle | None,
        patch: OntologyPatch,
        merged: OntologyBundle,
    ) -> list[SemanticReviewIssue]: ...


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
    generation_mode: Literal[
        "imported_bundle", "existing_asset", "manual_patch", "online_extraction"
    ] = "imported_bundle"
    import_mode: Literal["subgraph_upsert", "full_snapshot"] = "subgraph_upsert"
    degradation_notice: str = ""
    proposed_by: str = ""
    created_at: str = ""
    upserts: dict[str, list[dict[str, Any]]] = Field(default_factory=dict)
    deprecate: list[dict[str, str | None]] = Field(default_factory=list)
    deprecation_decisions: dict[str, DeprecationDecision] = Field(default_factory=dict)
    explicit_deletes: list[str] = Field(default_factory=list)
    excluded_codes: list[str] = Field(default_factory=list)
    sources: list[SourceRecord] = Field(default_factory=list)
    text_samples: list[TextToGraphSample] = Field(default_factory=list)
    domain_rules: str | None = None
    modeling_notes: dict[str, Any] | None = None
    auto_review: dict[str, Any] | None = None
    source_session_id: str | None = None
    review_comment: str = ""
    reviewed_by: str | None = None
    reviewed_at: str | None = None
    released_version: str | None = None
    module_reviews: dict[str, dict[str, Any]] = Field(default_factory=dict)

    def declared_upserted_codes(self) -> set[str]:
        """Return every `code` explicitly present in `upserts` (including unchanged closure parents)."""
        codes: set[str] = set()
        for items in self.upserts.values():
            if isinstance(items, list):
                for raw in items:
                    if isinstance(raw, dict):
                        c_str = str(raw.get("code") or "").strip()
                        if c_str:
                            codes.add(c_str)
        return codes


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
