"""Actor context dependency for single-owner local dev (ADR 0010) and built-in team auth."""

from __future__ import annotations

from fastapi import Depends, Header, HTTPException, Request
from pydantic import BaseModel

from workbench.auth import (
    SESSION_COOKIE_NAME,
    get_user_by_id,
    resolve_auth_secret,
    verify_session_token_claims,
)
from workbench.config import WorkbenchSettings, get_settings


class ActorContext(BaseModel):
    """Identifies the responsible human owner/member for commits, reviews, and releases."""

    name: str
    email: str
    role: str = "domain_owner"
    user_id: str | None = None
    username: str | None = None

    @property
    def is_admin(self) -> bool:
        return self.role in {"admin", "domain_owner"}

    @property
    def owner_key(self) -> str:
        return self.username or self.name


def extract_session_token(request: Request) -> str | None:
    """Extract session token from HttpOnly cookie or optional Authorization Bearer header."""
    cookie_token = request.cookies.get(SESSION_COOKIE_NAME)
    if cookie_token:
        return cookie_token.strip()
    auth_hdr = request.headers.get("authorization", "")
    if auth_hdr.lower().startswith("bearer "):
        return auth_hdr[7:].strip()
    return None


def resolve_optional_actor(
    request: Request,
    settings: WorkbenchSettings,
    *,
    x_actor_name: str | None = None,
    x_actor_email: str | None = None,
) -> ActorContext | None:
    """Resolve authenticated actor if present; returns local owner when auth is disabled."""
    if not settings.auth_enabled:
        if settings.trust_actor_headers:
            hdr_name = x_actor_name if x_actor_name is not None else request.headers.get("X-Actor-Name")
            hdr_email = x_actor_email if x_actor_email is not None else request.headers.get("X-Actor-Email")
            name = (hdr_name or "").strip() or settings.owner_name
            email = (hdr_email or "").strip() or settings.owner_email
        else:
            name = settings.owner_name
            email = settings.owner_email
        return ActorContext(name=name, email=email, role="domain_owner")

    token = extract_session_token(request)
    if not token:
        return None
    secret = resolve_auth_secret(settings)
    claims = verify_session_token_claims(token, secret)
    if claims is None:
        return None
    user_id, token_version = claims
    user = get_user_by_id(settings.data_dir, user_id)
    if user is None or not user.is_active or user.token_version != token_version:
        return None
    return ActorContext(
        name=user.display_name,
        email=f"{user.username}@workbench.local",
        role=user.role,
        user_id=user.user_id,
        username=user.username,
    )


def get_actor_context(
    request: Request,
    x_actor_name: str | None = Header(default=None, alias="X-Actor-Name"),
    x_actor_email: str | None = Header(default=None, alias="X-Actor-Email"),
    settings: WorkbenchSettings = Depends(get_settings),
) -> ActorContext:
    """Resolve acting user; enforces HTTP 401 when WORKBENCH_AUTH_ENABLED=true."""
    actor = resolve_optional_actor(
        request,
        settings,
        x_actor_name=x_actor_name,
        x_actor_email=x_actor_email,
    )
    if actor is None:
        raise HTTPException(status_code=401, detail="请先登录工作台")
    return actor


def require_admin(actor: ActorContext = Depends(get_actor_context)) -> ActorContext:
    """Enforce admin/domain_owner role for privileged operations."""
    if not actor.is_admin:
        raise HTTPException(status_code=403, detail="仅领域负责人可执行此操作")
    return actor


def ensure_owner_or_admin(
    owner_key: str | None,
    actor: ActorContext,
    settings: WorkbenchSettings,
    *,
    resource_label: str = "会话",
) -> None:
    """Enforce ownership by unique owner_key when team auth is enabled (admins can access all)."""
    if not settings.auth_enabled or actor.is_admin:
        return
    clean_owner = (owner_key or "").strip()
    if not clean_owner or clean_owner != actor.owner_key:
        raise HTTPException(status_code=403, detail=f"无权访问他人的{resource_label}")


def ensure_session_owner(
    owner_key: str | None,
    actor: ActorContext,
    settings: WorkbenchSettings,
    *,
    resource_label: str = "会话",
) -> None:
    """Enforce strict per-account ownership for private agent sessions (no admin cross-account bypass)."""
    if not settings.auth_enabled:
        return
    clean_owner = (owner_key or "").strip()
    if not clean_owner or clean_owner != actor.owner_key:
        raise HTTPException(status_code=403, detail=f"无权访问他人的{resource_label}")


def resolve_storage_owner_key(actor: ActorContext, settings: WorkbenchSettings) -> str:
    """Return canonical per-account storage owner key (`local` when auth is disabled)."""
    if not settings.auth_enabled:
        return "local"
    return (actor.username or actor.owner_key or "local").strip().lower()
