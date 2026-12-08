"""Actor context dependency for single-owner audit attribution (ADR 0010)."""

from __future__ import annotations

from fastapi import Depends, Header
from pydantic import BaseModel

from workbench.config import WorkbenchSettings, get_settings


class ActorContext(BaseModel):
    """Identifies the responsible human owner for commits, reviews, and releases."""

    name: str
    email: str
    role: str = "domain_owner"


def get_actor_context(
    x_actor_name: str | None = Header(default=None, alias="X-Actor-Name"),
    x_actor_email: str | None = Header(default=None, alias="X-Actor-Email"),
    settings: WorkbenchSettings = Depends(get_settings),
) -> ActorContext:
    """Resolve the acting Domain Owner strictly from server configuration unless trusted SSO proxy is enabled."""
    if settings.trust_actor_headers:
        name = (x_actor_name or "").strip() or settings.owner_name
        email = (x_actor_email or "").strip() or settings.owner_email
    else:
        name = settings.owner_name
        email = settings.owner_email
    return ActorContext(name=name, email=email, role="domain_owner")
