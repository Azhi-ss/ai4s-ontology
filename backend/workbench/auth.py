"""Built-in lightweight team authentication (stdlib scrypt + HMAC-SHA256 HttpOnly cookies)."""

from __future__ import annotations

import base64
from collections import deque
from dataclasses import dataclass
import hashlib
import hmac
import json
from pathlib import Path
import re
import secrets
import sqlite3
import threading
import time
from typing import Any
import uuid

from workbench.config import WorkbenchSettings
from workbench.governance.snapshot_store import utc_now_iso

SESSION_COOKIE_NAME = "wb_session"
SESSION_TTL_SECONDS = 14 * 24 * 3600
_USERNAME_RE = re.compile(r"^[a-zA-Z0-9._-]{2,40}$")
_VALID_ROLES = {"admin", "member"}


class SlidingWindowRateLimiter:
    """Thread-safe zero-dependency in-memory sliding-window rate limiter for auth endpoints."""

    def __init__(self, *, max_attempts: int = 10, window_seconds: float = 60.0) -> None:
        self.max_attempts = max(1, int(max_attempts))
        self.window_seconds = max(1.0, float(window_seconds))
        self._lock = threading.Lock()
        self._buckets: dict[str, deque[float]] = {}

    def check_and_record(self, keys: list[str], *, now: float | None = None) -> tuple[bool, int]:
        """Return (allowed, retry_after_seconds); records attempt only when allowed."""
        ts = time.monotonic() if now is None else float(now)
        cutoff = ts - self.window_seconds
        clean_keys = [k for k in dict.fromkeys(keys) if k]
        if not clean_keys:
            return True, 0
        with self._lock:
            retry_after = 0
            for key in clean_keys:
                q = self._buckets.get(key)
                if q is not None:
                    while q and q[0] <= cutoff:
                        q.popleft()
                    if not q:
                        self._buckets.pop(key, None)
                    elif len(q) >= self.max_attempts:
                        wait = int(max(1, self.window_seconds - (ts - q[0]) + 0.999))
                        retry_after = max(retry_after, wait)
            if retry_after > 0:
                return False, retry_after
            for key in clean_keys:
                q = self._buckets.setdefault(key, deque())
                q.append(ts)
            return True, 0

    def reset(self) -> None:
        with self._lock:
            self._buckets.clear()


@dataclass(frozen=True)
class AuthUser:
    user_id: str
    username: str
    display_name: str
    role: str
    is_active: bool
    created_at: str
    updated_at: str
    token_version: int = 1

    def to_public_dict(self) -> dict[str, Any]:
        return {
            "user_id": self.user_id,
            "username": self.username,
            "display_name": self.display_name,
            "role": self.role,
            "is_active": self.is_active,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


def _connect(data_dir: Path) -> sqlite3.Connection:
    # Lazy import avoids circular dependency (state_db -> actor -> auth).
    from workbench.governance.state_db import get_db_connection, init_sqlite_db

    sqlite_path = init_sqlite_db(data_dir)
    return get_db_connection(sqlite_path)


def hash_password(password: str) -> str:
    """Hash a password with Python stdlib scrypt (N=16384, r=8, p=1)."""
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**14, r=8, p=1, dklen=32)
    return "scrypt$%s$%s" % (
        base64.urlsafe_b64encode(salt).decode("ascii"),
        base64.urlsafe_b64encode(dk).decode("ascii"),
    )


def verify_password(password: str, stored_hash: str) -> bool:
    """Constant-time scrypt password verification."""
    try:
        algo, salt_b64, dk_b64 = stored_hash.split("$", 2)
        if algo != "scrypt":
            return False
        salt = base64.urlsafe_b64decode(salt_b64.encode("ascii"))
        expected = base64.urlsafe_b64decode(dk_b64.encode("ascii"))
    except Exception:  # noqa: BLE001
        return False
    actual = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**14, r=8, p=1, dklen=len(expected))
    return hmac.compare_digest(actual, expected)


def resolve_auth_secret(settings: WorkbenchSettings) -> bytes:
    """Return signing secret from settings or persist a generated key under .workbench/auth_secret."""
    if settings.auth_secret.strip():
        return settings.auth_secret.strip().encode("utf-8")
    secret_file = settings.data_dir / ".workbench" / "auth_secret"
    secret_file.parent.mkdir(parents=True, exist_ok=True)
    if secret_file.is_file():
        val = secret_file.read_text(encoding="utf-8").strip()
        if val:
            return val.encode("utf-8")
    generated = secrets.token_urlsafe(48)
    secret_file.write_text(generated + "\n", encoding="utf-8")
    try:
        secret_file.chmod(0o600)
    except OSError:
        pass
    return generated.encode("utf-8")


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(text: str) -> bytes:
    pad = "=" * ((4 - len(text) % 4) % 4)
    return base64.urlsafe_b64decode((text + pad).encode("ascii"))


def create_session_token(
    user_id: str,
    secret: bytes,
    *,
    token_version: int = 1,
    ttl_seconds: int = SESSION_TTL_SECONDS,
) -> str:
    """Create an HMAC-SHA256 signed session token bound to user_id and token_version."""
    payload = {
        "uid": user_id,
        "tv": int(token_version),
        "exp": int(time.time()) + int(ttl_seconds),
    }
    payload_b64 = _b64url_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    sig = hmac.new(secret, payload_b64.encode("ascii"), hashlib.sha256).digest()
    return f"{payload_b64}.{_b64url_encode(sig)}"


def verify_session_token_claims(token: str, secret: bytes) -> tuple[str, int] | None:
    """Verify HMAC signature and expiry; return (user_id, token_version) or None."""
    if not token or "." not in token:
        return None
    try:
        payload_b64, sig_b64 = token.split(".", 1)
        expected = hmac.new(secret, payload_b64.encode("ascii"), hashlib.sha256).digest()
        actual = _b64url_decode(sig_b64)
        if not hmac.compare_digest(actual, expected):
            return None
        payload = json.loads(_b64url_decode(payload_b64).decode("utf-8"))
        if not isinstance(payload, dict):
            return None
        exp = int(payload.get("exp", 0))
        uid = str(payload.get("uid", "")).strip()
        tv = int(payload.get("tv", 0))
        if not uid or tv < 1 or exp < int(time.time()):
            return None
        return uid, tv
    except Exception:  # noqa: BLE001
        return None


def verify_session_token(token: str, secret: bytes) -> str | None:
    """Verify HMAC signature and expiry; return user_id or None."""
    claims = verify_session_token_claims(token, secret)
    return claims[0] if claims is not None else None


def _row_to_user(row: sqlite3.Row) -> AuthUser:
    raw_tv = row["token_version"] if "token_version" in row.keys() else 1
    return AuthUser(
        user_id=str(row["user_id"]),
        username=str(row["username"]),
        display_name=str(row["display_name"]),
        role=str(row["role"]),
        is_active=bool(row["is_active"]),
        created_at=str(row["created_at"]),
        updated_at=str(row["updated_at"]),
        token_version=int(raw_tv) if raw_tv is not None else 1,
    )


def normalize_username(username: str) -> str:
    clean = (username or "").strip().lower()
    if not _USERNAME_RE.match(clean):
        raise ValueError("用户名需为 2-40 位字母、数字或 ._- 字符")
    return clean


def validate_password(password: str) -> str:
    if not password or len(password) < 6:
        raise ValueError("密码长度至少 6 位")
    if len(password) > 128:
        raise ValueError("密码长度不能超过 128 位")
    return password


def count_users(data_dir: Path) -> int:
    with _connect(data_dir) as conn:
        row = conn.execute("SELECT COUNT(*) AS cnt FROM users").fetchone()
        return int(row["cnt"]) if row else 0


def list_users(data_dir: Path) -> list[AuthUser]:
    with _connect(data_dir) as conn:
        rows = conn.execute(
            "SELECT user_id, username, display_name, role, is_active, token_version, created_at, updated_at "
            "FROM users ORDER BY CASE WHEN role = 'admin' THEN 0 ELSE 1 END, created_at ASC"
        ).fetchall()
    return [_row_to_user(r) for r in rows]


def get_user_by_id(data_dir: Path, user_id: str) -> AuthUser | None:
    with _connect(data_dir) as conn:
        row = conn.execute(
            "SELECT user_id, username, display_name, role, is_active, token_version, created_at, updated_at "
            "FROM users WHERE user_id = ?",
            (user_id,),
        ).fetchone()
    return _row_to_user(row) if row else None


def get_user_by_username(data_dir: Path, username: str) -> AuthUser | None:
    clean = (username or "").strip().lower()
    if not clean:
        return None
    with _connect(data_dir) as conn:
        row = conn.execute(
            "SELECT user_id, username, display_name, role, is_active, token_version, created_at, updated_at "
            "FROM users WHERE username = ?",
            (clean,),
        ).fetchone()
    return _row_to_user(row) if row else None


def bump_user_token_version(data_dir: Path, user_id: str) -> int:
    """Increment user's token_version so all previously issued session cookies immediately become invalid."""
    now = utc_now_iso()
    with _connect(data_dir) as conn:
        conn.execute(
            "UPDATE users SET token_version = token_version + 1, updated_at = ? WHERE user_id = ?",
            (now, user_id),
        )
        conn.commit()
        row = conn.execute(
            "SELECT token_version FROM users WHERE user_id = ?", (user_id,)
        ).fetchone()
    return int(row["token_version"]) if row else 1


def create_user(
    data_dir: Path,
    *,
    username: str,
    display_name: str,
    password: str,
    role: str = "member",
) -> AuthUser:
    clean_username = normalize_username(username)
    clean_display = (display_name or "").strip() or clean_username
    validate_password(password)
    clean_role = (role or "member").strip().lower()
    if clean_role not in _VALID_ROLES:
        raise ValueError(f"无效角色: {role}")

    now = utc_now_iso()
    user_id = f"usr-{uuid.uuid4().hex[:12]}"
    pw_hash = hash_password(password)
    with _connect(data_dir) as conn:
        try:
            conn.execute(
                """
                INSERT INTO users (
                    user_id, username, display_name, role, password_hash, is_active, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, 1, ?, ?)
                """,
                (user_id, clean_username, clean_display, clean_role, pw_hash, now, now),
            )
            conn.commit()
        except sqlite3.IntegrityError as exc:
            raise ValueError(f"用户名 {clean_username!r} 已被注册") from exc
    return AuthUser(
        user_id=user_id,
        username=clean_username,
        display_name=clean_display,
        role=clean_role,
        is_active=True,
        created_at=now,
        updated_at=now,
    )


def authenticate_user(data_dir: Path, *, username: str, password: str) -> AuthUser | None:
    clean = (username or "").strip().lower()
    if not clean or not password:
        return None
    with _connect(data_dir) as conn:
        row = conn.execute(
            "SELECT user_id, username, display_name, role, password_hash, is_active, token_version, created_at, updated_at "
            "FROM users WHERE username = ?",
            (clean,),
        ).fetchone()
    if row is None or not bool(row["is_active"]):
        return None
    if not verify_password(password, str(row["password_hash"])):
        return None
    return _row_to_user(row)


def change_own_password(
    data_dir: Path, *, user_id: str, old_password: str, new_password: str
) -> int:
    """Update password and bump token_version to revoke all prior sessions; returns new token_version."""
    validate_password(new_password)
    with _connect(data_dir) as conn:
        row = conn.execute(
            "SELECT password_hash, token_version FROM users WHERE user_id = ? AND is_active = 1",
            (user_id,),
        ).fetchone()
        if row is None or not verify_password(old_password, str(row["password_hash"])):
            raise ValueError("当前密码不正确")
        next_tv = int(row["token_version"] or 1) + 1
        conn.execute(
            "UPDATE users SET password_hash = ?, token_version = ?, updated_at = ? WHERE user_id = ?",
            (hash_password(new_password), next_tv, utc_now_iso(), user_id),
        )
        conn.commit()
    return next_tv


def update_user_admin(
    data_dir: Path,
    user_id: str,
    *,
    role: str | None = None,
    is_active: bool | None = None,
    display_name: str | None = None,
    reset_password: str | None = None,
) -> AuthUser:
    with _connect(data_dir) as conn:
        row = conn.execute(
            "SELECT user_id, username, display_name, role, is_active, token_version, created_at, updated_at "
            "FROM users WHERE user_id = ?",
            (user_id,),
        ).fetchone()
        if row is None:
            raise KeyError(f"用户不存在: {user_id}")
        current = _row_to_user(row)
        new_role = current.role if role is None else role.strip().lower()
        if new_role not in _VALID_ROLES:
            raise ValueError(f"无效角色: {role}")
        new_active = current.is_active if is_active is None else bool(is_active)
        new_display = (
            current.display_name
            if display_name is None
            else ((display_name or "").strip() or current.username)
        )

        # Never disable or demote the last active admin
        if current.role == "admin" and current.is_active and (new_role != "admin" or not new_active):
            cnt_row = conn.execute(
                "SELECT COUNT(*) AS cnt FROM users WHERE role = 'admin' AND is_active = 1 AND user_id != ?",
                (user_id,),
            ).fetchone()
            if not cnt_row or int(cnt_row["cnt"]) == 0:
                raise ValueError("不能停用或降级最后一个管理员账号")

        should_revoke = (
            (new_role != current.role)
            or (new_active != current.is_active)
            or (not new_active)
            or (reset_password is not None and reset_password != "")
        )
        next_tv = current.token_version + 1 if should_revoke else current.token_version
        now = utc_now_iso()
        if reset_password is not None and reset_password != "":
            validate_password(reset_password)
            conn.execute(
                "UPDATE users SET role = ?, is_active = ?, display_name = ?, password_hash = ?, "
                "token_version = ?, updated_at = ? WHERE user_id = ?",
                (
                    new_role,
                    1 if new_active else 0,
                    new_display,
                    hash_password(reset_password),
                    next_tv,
                    now,
                    user_id,
                ),
            )
        else:
            conn.execute(
                "UPDATE users SET role = ?, is_active = ?, display_name = ?, token_version = ?, updated_at = ? "
                "WHERE user_id = ?",
                (new_role, 1 if new_active else 0, new_display, next_tv, now, user_id),
            )
        conn.commit()
        updated = conn.execute(
            "SELECT user_id, username, display_name, role, is_active, token_version, created_at, updated_at "
            "FROM users WHERE user_id = ?",
            (user_id,),
        ).fetchone()
    return _row_to_user(updated)


def ensure_bootstrap_admin(settings: WorkbenchSettings) -> AuthUser | None:
    """Idempotently create the bootstrap admin from WORKBENCH_ADMIN_USERNAME/PASSWORD when auth is enabled."""
    if not settings.auth_enabled:
        return None
    resolve_auth_secret(settings)
    admin_pw = settings.admin_password.strip()
    if not admin_pw:
        return None
    admin_user = settings.admin_username.strip().lower() or "admin"
    existing = get_user_by_username(settings.data_dir, admin_user)
    if existing is not None:
        return existing
    return create_user(
        settings.data_dir,
        username=admin_user,
        display_name="管理员",
        password=admin_pw,
        role="admin",
    )
