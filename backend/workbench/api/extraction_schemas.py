"""Pydantic request schemas for `/api/v1/extraction/*` routes."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from workbench.extraction.session_service import TurnAction


class AcademicSearchRequest(BaseModel):
    query: str
    domain_id: str | None = None
    limit: int = Field(default=8, ge=1, le=25)
    stub_mode: bool = False


class ExtractionJobCreateRequest(BaseModel):
    mode: Literal["incremental", "cold_start"] = "incremental"
    domain_id: str
    domain_name: str | None = None
    baseline_version: str | None = None
    topic: str
    scope_boundary: str = ""
    selected_source_ids: list[str] = Field(default_factory=list)
    selected_search_candidates: list[dict[str, Any]] = Field(default_factory=list)
    allow_auto_search: bool = True
    draft_label: str | None = None
    stub_mode: bool = False
    stub_delay_ms: int | None = Field(default=None, ge=0, le=30000)


class ExtractionSessionCreateRequest(BaseModel):
    mode: Literal["incremental", "cold_start"] = "incremental"
    domain_id: str | None = None
    domain_name: str | None = None
    baseline_version: str | None = None
    target_module_id: str | None = None
    target_module_ids: list[str] | None = None
    title: str | None = None


class ExtractionSessionPatchRequest(BaseModel):
    mode: Literal["incremental", "cold_start"] | None = None
    domain_id: str | None = None
    domain_name: str | None = None
    baseline_version: str | None = None
    target_module_id: str | None = None
    target_module_ids: list[str] | None = None
    title: str | None = None
    pinned: bool | None = None
    selected_candidate_ids: list[str] | None = None
    excluded_codes: list[str] | None = None


class ExtractionSessionMessageRequest(BaseModel):
    content: str = ""
    action: TurnAction = "auto"
    selected_candidate_ids: list[str] | None = None
    model_id: str | None = None
    direct_bypass: bool = False
    stub_mode: bool = False
    stub_delay_ms: int | None = Field(default=None, ge=0, le=30000)


class ExtractionSessionSubmitRequest(BaseModel):
    excluded_codes: list[str] | None = None
    title: str | None = None
    draft_label: str | None = None
