"""Worker authentication: the shared bearer value, and the admission header of claim calls."""

from __future__ import annotations

import hmac

from fastapi import Request

from castline_control.errors import ApiError
from castline_control.settings import Settings

ADMISSION_HEADER = "X-Castline-Admission-Value"


def require_worker(request: Request) -> None:
    """Dependency: `Authorization: Bearer <CASTLINE_WORKER_AUTH>` or `401 worker_auth`."""
    settings: Settings = request.app.state.settings
    expected = settings.castline_worker_auth or ""
    header = request.headers.get("authorization", "")
    scheme, _, value = header.partition(" ")
    value = value.strip()
    if (
        not expected
        or scheme.lower() != "bearer"
        or not value
        or not hmac.compare_digest(value.encode(), expected.encode())
    ):
        raise ApiError(401, "worker_auth", "worker authentication missing or wrong")


def admission_header(request: Request) -> str | None:
    """The claim's admission value as the caller sent it, None when missing or empty."""
    return request.headers.get(ADMISSION_HEADER) or None


def not_held(claim_id: str) -> ApiError:
    """The one 403 of every claim call: the same text whatever the reason."""
    return ApiError(403, "claim_not_held", f"this slot does not hold claim {claim_id}")
