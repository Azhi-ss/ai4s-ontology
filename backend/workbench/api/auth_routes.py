"""Team authentication and user-management API routes (1A built-in accounts + invite code)."""

from __future__ import annotations

import hmac
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from workbench.actor import (
    ActorContext,
    get_actor_context,
    require_admin,
    resolve_optional_actor,
)
from workbench.auth import (
    SESSION_COOKIE_NAME,
    SESSION_TTL_SECONDS,
    SlidingWindowRateLimiter,
    authenticate_user,
    bump_user_token_version,
    change_own_password,
    count_users,
    create_session_token,
    create_user,
    list_users,
    resolve_auth_secret,
    update_user_admin,
)
from workbench.config import WorkbenchSettings, get_settings

router = APIRouter(prefix="/auth", tags=["auth"])
_DEFAULT_AUTH_RATE_LIMITER = SlidingWindowRateLimiter(max_attempts=10, window_seconds=60.0)


def reset_auth_rate_limiter(request_or_app: Any | None = None) -> None:
    """Reset in-memory auth rate limiter (useful for isolated tests)."""
    if request_or_app is not None:
        state = getattr(request_or_app, "state", None)
        limiter = getattr(state, "auth_rate_limiter", None)
        if isinstance(limiter, SlidingWindowRateLimiter):
            limiter.reset()
            return
    _DEFAULT_AUTH_RATE_LIMITER.reset()


def _enforce_auth_rate_limit(request: Request, *, action: str, username: str) -> None:
    limiter = getattr(getattr(request, "app", None), "state", None)
    active_limiter = getattr(limiter, "auth_rate_limiter", None)
    if not isinstance(active_limiter, SlidingWindowRateLimiter):
        active_limiter = _DEFAULT_AUTH_RATE_LIMITER
    client_ip = request.client.host if request.client and request.client.host else "unknown"
    norm_user = (username or "").strip().lower()
    keys = [f"{action}:ip:{client_ip}"]
    if norm_user:
        keys.append(f"{action}:user:{norm_user}")
    allowed, retry_after = active_limiter.check_and_record(keys)
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail="请求过于频繁，请稍后再试",
            headers={"Retry-After": str(retry_after)},
        )


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)


class RegisterRequest(BaseModel):
    username: str = Field(min_length=2, max_length=40)
    display_name: str = Field(default="", max_length=64)
    password: str = Field(min_length=6, max_length=128)
    invite_code: str = Field(default="", max_length=128)


class ChangePasswordRequest(BaseModel):
    old_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=6, max_length=128)


class AdminCreateUserRequest(BaseModel):
    username: str = Field(min_length=2, max_length=40)
    display_name: str = Field(default="", max_length=64)
    password: str = Field(min_length=6, max_length=128)
    role: str = Field(default="member")


class AdminUpdateUserRequest(BaseModel):
    role: str | None = None
    is_active: bool | None = None
    display_name: str | None = Field(default=None, max_length=64)
    reset_password: str | None = Field(default=None, max_length=128)


def _set_session_cookie(
    response: Response,
    user_id: str,
    settings: WorkbenchSettings,
    *,
    token_version: int = 1,
) -> None:
    token = create_session_token(
        user_id, resolve_auth_secret(settings), token_version=token_version
    )
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        max_age=SESSION_TTL_SECONDS,
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
        path="/",
    )


@router.get("/me")
def get_auth_me(
    request: Request,
    settings: WorkbenchSettings = Depends(get_settings),
) -> dict[str, Any]:
    """Return current authentication status and actor profile (always HTTP 200)."""
    if not settings.auth_enabled:
        actor = resolve_optional_actor(request, settings)
        return {
            "auth_enabled": False,
            "authenticated": True,
            "has_users": True,
            "needs_setup": False,
            "invite_required": False,
            "user": {
                "user_id": "local-owner",
                "username": actor.name if actor else settings.owner_name,
                "display_name": actor.name if actor else settings.owner_name,
                "role": "admin",
                "is_active": True,
            },
        }

    total_users = count_users(settings.data_dir)
    actor = resolve_optional_actor(request, settings)
    if actor is None:
        return {
            "auth_enabled": True,
            "authenticated": False,
            "has_users": total_users > 0,
            "needs_setup": total_users == 0,
            "invite_required": bool(settings.invite_code.strip()) and total_users > 0,
            "user": None,
        }
    return {
        "auth_enabled": True,
        "authenticated": True,
        "has_users": total_users > 0,
        "needs_setup": False,
        "invite_required": bool(settings.invite_code.strip()),
        "user": {
            "user_id": actor.user_id,
            "username": actor.username,
            "display_name": actor.name,
            "role": actor.role,
            "is_active": True,
        },
    }


@router.post("/login")
def login(
    request: Request,
    body: LoginRequest,
    response: Response,
    settings: WorkbenchSettings = Depends(get_settings),
) -> dict[str, Any]:
    if not settings.auth_enabled:
        raise HTTPException(status_code=400, detail="当前未启用团队认证模式")
    _enforce_auth_rate_limit(request, action="login", username=body.username)
    user = authenticate_user(
        settings.data_dir,
        username=body.username,
        password=body.password,
    )
    if user is None:
        raise HTTPException(status_code=401, detail="用户名或密码错误，或账号已停用")
    _set_session_cookie(response, user.user_id, settings, token_version=user.token_version)
    return {"ok": True, "user": user.to_public_dict()}


@router.post("/register")
def register(
    request: Request,
    body: RegisterRequest,
    response: Response,
    settings: WorkbenchSettings = Depends(get_settings),
) -> dict[str, Any]:
    if not settings.auth_enabled:
        raise HTTPException(status_code=400, detail="当前未启用团队认证模式")
    _enforce_auth_rate_limit(request, action="register", username=body.username)
    total_users = count_users(settings.data_dir)
    is_first_user = total_users == 0
    expected_code = settings.invite_code.strip()
    if not is_first_user:
        if not expected_code:
            raise HTTPException(status_code=403, detail="当前未开放自助注册，请联系管理员创建账号")
        if not hmac.compare_digest((body.invite_code or "").strip(), expected_code):
            raise HTTPException(status_code=403, detail="团队邀请码不正确")
    try:
        user = create_user(
            settings.data_dir,
            username=body.username,
            display_name=body.display_name,
            password=body.password,
            role="admin" if is_first_user else "member",
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    _set_session_cookie(response, user.user_id, settings, token_version=user.token_version)
    return {"ok": True, "user": user.to_public_dict()}


@router.post("/logout")
def logout(
    request: Request,
    response: Response,
    settings: WorkbenchSettings = Depends(get_settings),
) -> dict[str, Any]:
    if settings.auth_enabled:
        actor = resolve_optional_actor(request, settings)
        if actor is not None and actor.user_id:
            bump_user_token_version(settings.data_dir, actor.user_id)
    response.delete_cookie(key=SESSION_COOKIE_NAME, path="/")
    return {"ok": True}


@router.post("/password")
def update_my_password(
    body: ChangePasswordRequest,
    response: Response,
    actor: ActorContext = Depends(get_actor_context),
    settings: WorkbenchSettings = Depends(get_settings),
) -> dict[str, Any]:
    if not settings.auth_enabled or not actor.user_id:
        raise HTTPException(status_code=400, detail="本地免登录模式下无需修改密码")
    try:
        new_tv = change_own_password(
            settings.data_dir,
            user_id=actor.user_id,
            old_password=body.old_password,
            new_password=body.new_password,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    _set_session_cookie(response, actor.user_id, settings, token_version=new_tv)
    return {"ok": True}


@router.get("/users")
def admin_list_users(
    _admin: ActorContext = Depends(require_admin),
    settings: WorkbenchSettings = Depends(get_settings),
) -> dict[str, Any]:
    users = [u.to_public_dict() for u in list_users(settings.data_dir)]
    return {"users": users, "invite_enabled": bool(settings.invite_code.strip())}


@router.post("/users")
def admin_create_user(
    body: AdminCreateUserRequest,
    _admin: ActorContext = Depends(require_admin),
    settings: WorkbenchSettings = Depends(get_settings),
) -> dict[str, Any]:
    try:
        user = create_user(
            settings.data_dir,
            username=body.username,
            display_name=body.display_name,
            password=body.password,
            role=body.role,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True, "user": user.to_public_dict()}


@router.patch("/users/{user_id}")
def admin_update_user(
    user_id: str,
    body: AdminUpdateUserRequest,
    _admin: ActorContext = Depends(require_admin),
    settings: WorkbenchSettings = Depends(get_settings),
) -> dict[str, Any]:
    try:
        user = update_user_admin(
            settings.data_dir,
            user_id,
            role=body.role,
            is_active=body.is_active,
            display_name=body.display_name,
            reset_password=body.reset_password,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True, "user": user.to_public_dict()}
