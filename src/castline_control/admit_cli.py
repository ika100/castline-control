"""`castline-admit`: the admission step spec 265 runs per claim (stdin JSON -> stdout JSON)."""

from __future__ import annotations

import json
import sys
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any, TextIO

import httpx

from castline_control import admission, keys
from castline_control.cplat import Cplat, CplatError
from castline_control.github_app import GitHubApp, GitHubUnavailable
from castline_control.keys import Keys
from castline_control.runner import SubprocessRunner
from castline_control.settings import Settings

GITHUB_API = "https://api.github.com"

Services = tuple[GitHubApp, Cplat, Keys]


def build_services() -> Services:
    """GitHub client, `cplat` wrapper and keys from the environment."""
    settings = Settings()
    pem = settings.castline_github_app_private_key or ""
    gh = GitHubApp(
        httpx.Client(base_url=GITHUB_API),
        settings.castline_github_app_id or "",
        pem,
        lambda: datetime.now(UTC),
    )
    return gh, Cplat(SubprocessRunner(), settings, gh.control_token), keys.derive(pem)


def answer(request: dict[str, Any], services: Services) -> dict[str, Any]:
    """The admission answer for one request; never raises on a GitHub or dispatcher failure."""
    gh, cplat, keyset = services
    try:
        verdict = admission.decide(request, gh, cplat, keyset)
    except GitHubUnavailable:
        return {"admit": False, "reason": "github unavailable"}
    except (CplatError, ValueError):
        return {"admit": False, "reason": "dispatcher unavailable"}
    if not verdict.admit:
        return {"admit": False, "reason": verdict.reason or "declined"}
    out: dict[str, Any] = {"admit": True, "value": verdict.value}
    if verdict.issue is not None:
        out["issue"] = verdict.issue
    return out


def _result(raw: str, services: Callable[[], Services]) -> dict[str, Any]:
    try:
        request = json.loads(raw)
    except ValueError:
        request = None
    if not isinstance(request, dict):
        return {"admit": False, "reason": "invalid admission request"}
    try:
        built = services()
    except (ValueError, KeyError):
        return {"admit": False, "reason": "castline-admit is not configured"}
    return answer(request, built)


def main(
    argv: list[str] | None = None,
    *,
    stdin: TextIO | None = None,
    stdout: TextIO | None = None,
    services: Callable[[], Services] = build_services,
) -> int:
    """Read one request, print one JSON object, always exit 0."""
    del argv
    result = _result((stdin or sys.stdin).read(), services)
    (stdout or sys.stdout).write(json.dumps(result) + "\n")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
