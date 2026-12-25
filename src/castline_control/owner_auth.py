"""Owner sign-in guard: a GitHub token of an admin of the system repo, checked first."""

from __future__ import annotations

import hashlib
import threading
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import Header, Request

from castline_control.errors import ApiError
from castline_control.github_app import AdminCheck, GitHubUnavailable

CACHE_SECONDS = 60
MISSING_MESSAGE = "GitHub sign-in missing: send Authorization: Bearer <GitHub token>"
REJECTED_MESSAGE = "GitHub did not accept the sign-in token; sign in again"

_cache_lock = threading.Lock()


class OwnerCache:
    """Sign-in checks kept for 60 s, keyed by the SHA-256 of the token (never the token)."""

    def __init__(self, seconds: int = CACHE_SECONDS) -> None:
        self._ttl = timedelta(seconds=seconds)
        self._lock = threading.Lock()
        self._entries: dict[str, tuple[datetime, AdminCheck]] = {}

    def get(self, token: str, now: datetime) -> AdminCheck | None:
        key = hashlib.sha256(token.encode()).hexdigest()
        with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                return None
            if now - entry[0] >= self._ttl:
                del self._entries[key]
                return None
            return entry[1]

    def put(self, token: str, now: datetime, check: AdminCheck) -> None:
        key = hashlib.sha256(token.encode()).hexdigest()
        with self._lock:
            self._entries = {k: v for k, v in self._entries.items() if now - v[0] < self._ttl}
            self._entries[key] = (now, check)


def bearer_token(authorization: str | None) -> str | None:
    """The token of an `Authorization: Bearer <token>` header, else None."""
    if not authorization:
        return None
    parts = authorization.strip().split(None, 1)
    if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
        return None
    return parts[1].strip()


def _cache_of(state: Any) -> OwnerCache:
    with _cache_lock:
        cache = getattr(state, "owner_cache", None)
        if cache is None:
            cache = OwnerCache()
            state.owner_cache = cache
        assert isinstance(cache, OwnerCache)  # nosec B101 - type narrowing only
        return cache


def check_owner(state: Any, authorization: str | None) -> AdminCheck:
    """The four-step check of the design; raises ApiError, returns the admin's check."""
    token = bearer_token(authorization)
    if token is None:
        raise ApiError(401, "github_signin_missing", MISSING_MESSAGE)
    clock = getattr(state, "clock", None)
    now = clock() if clock is not None else datetime.now(UTC)
    cache = _cache_of(state)
    check = cache.get(token, now)
    if check is None:
        system_repo = state.settings.castline_system_repo or ""
        try:
            check = state.github.user_admin(token, system_repo)
        except GitHubUnavailable as exc:
            raise ApiError(503, "github_unavailable", "GitHub did not answer; try again") from exc
        cache.put(token, now, check)
    if not check.signed_in:
        raise ApiError(401, "github_signin_missing", REJECTED_MESSAGE)
    if not check.admin:
        raise ApiError(
            403,
            "admin_required",
            f"{check.login} lacks admin rights on {state.settings.castline_system_repo}",
        )
    return check


def require_owner(request: Request, authorization: str | None = Header(default=None)) -> AdminCheck:
    """FastAPI dependency of every owner call; runs before anything else."""
    return check_owner(request.app.state, authorization)
