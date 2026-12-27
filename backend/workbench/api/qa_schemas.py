"""Pydantic request schemas for QA, TBox, Agent config, and session API routes."""

from __future__ import annotations

from pydantic import BaseModel, Field


class QaRequest(BaseModel):
    question: str
    version: str | None = None


class AgentConfigUpdateRequest(BaseModel):
    mode: str = Field(default="auto")
    provider_id: str | None = None
    model: str | None = None
    base_url: str | None = None
    api_key: str | None = None


class AgentMessageInput(BaseModel):
    role: str
    content: str


class ScopeInput(BaseModel):
    domain_id: str
    version: str | None = None
    module_id: str = ""


class AgentChatRequest(BaseModel):
    messages: list[AgentMessageInput]
    version: str | None = None
    module_id: str | None = None
    session_id: str | None = None
    attachment_session_id: str | None = None
    model_id: str | None = None
    web_search_enabled: bool | None = None
    force_offline: bool = False


class MultiDomainAgentChatRequest(BaseModel):
    messages: list[AgentMessageInput]
    session_id: str | None = None
    attachment_session_id: str | None = None
    model_id: str | None = None
    scopes: list[ScopeInput] | None = None
    web_search_enabled: bool | None = None
    force_offline: bool = False


class SessionCreateRequest(BaseModel):
    domain_id: str | None = None
    version: str | None = None
    scopes: list[ScopeInput] | None = None
    title: str | None = None
    web_search_enabled: bool = True
    module_id: str | None = None


class SessionPatchRequest(BaseModel):
    scopes: list[ScopeInput] | None = None
    title: str | None = None
    pinned: bool | None = None
    web_search_enabled: bool | None = None
    module_id: str | None = None


class SessionImportDraftRequest(BaseModel):
    domain_id: str
    filename: str
    import_mode: str | None = None
    draft_id: str | None = None
    title: str | None = None
