"""Pydantic request schemas and constants for `/api/v1/*` governance routes."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from workbench.governance.module_review import ModuleReviewStatus
from workbench.meta_schema.models import DeprecationDecision, ProcessStageId

STAGE_COLUMNS: list[dict[str, str]] = [
    {"id": "recipe", "label": "实验与配方"},
    {"id": "process", "label": "工艺过程"},
    {"id": "characterize", "label": "表征与检测"},
    {"id": "quality", "label": "质量控制"},
]

MATURITY_LEVELS: dict[str, dict[str, str]] = {
    "0": {"label": "空", "color_hint": "light_gray_dashed"},
    "1": {"label": "草案 V0.x", "color_hint": "light_teal"},
    "2": {"label": "可审 V0.1+", "color_hint": "mid_green"},
    "3": {"label": "项目回流 V1", "color_hint": "dark_green"},
}


class MaturityUpdateRequest(BaseModel):
    level: Literal[0, 1, 2, 3] | None = None
    source_kind: Literal["seed_demo", "owner_confirmed"] = "owner_confirmed"
    note: str = ""
    evidence_refs: list[str] = Field(default_factory=list)


class GapCreateRequest(BaseModel):
    gap_id: str | None = None
    stage: ProcessStageId | None = None
    module_id: str | None = None
    target_code: str | None = None
    target_name: str = ""
    summary: str
    evidence_detail: str = ""
    confirmation_state: Literal[
        "unconfirmed", "owner_confirmed", "dismissed", "linked_proposal"
    ] = "owner_confirmed"


class GapPatchRequest(BaseModel):
    confirmation_state: Literal[
        "unconfirmed", "owner_confirmed", "dismissed", "linked_proposal"
    ] | None = None
    linked_proposal_id: str | None = None
    summary: str | None = None
    evidence_detail: str | None = None
    stage: ProcessStageId | None = None
    module_id: str | None = None
    cascade_close_proposal: bool = False


class ProposalCreateRequest(BaseModel):
    proposal_id: str | None = None
    baseline_version: str | None = None
    target_code: str | None = None
    stage: ProcessStageId | None = None
    module_id: str | None = None
    gap_id: str | None = None
    title: str
    rationale: str = ""
    proposed_change: dict[str, Any] = Field(default_factory=dict)


class ProposalUpdateRequest(BaseModel):
    status: Literal["open", "linked_draft", "resolved", "rejected"] | None = None
    review_comment: str | None = None


class RejectDraftRequest(BaseModel):
    comment: str = ""


class ApproveReleaseRequest(BaseModel):
    new_version: str | None = None
    review_comment: str = ""
    release_notes: str = ""
    excluded_codes: list[str] = Field(default_factory=list)
    major_rebuild: bool = False


class DeprecationDecisionsRequest(BaseModel):
    decisions: dict[str, DeprecationDecision] = Field(default_factory=dict)


class DraftModuleReviewRequest(BaseModel):
    status: ModuleReviewStatus = "approved"
    comment: str = ""
    maturity_label: str = ""
