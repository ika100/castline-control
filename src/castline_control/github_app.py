"""GitHub App client: App JWT, installation tokens, REST calls, user admin check."""

from __future__ import annotations

import os
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

import httpx
import jwt

TIMEOUT_SECONDS = 30.0
RETRIES = 2
REFRESH_MARGIN = timedelta(minutes=10)
JWT_LIFETIME = timedelta(minutes=10)

UNIT_PERMISSIONS: dict[str, str] = {
    "contents": "write",
    "pull_requests": "write",
    "actions": "write",
    "checks": "read",
    "statuses": "read",
    "metadata": "read",
}
CONTROL_PERMISSIONS: dict[str, str] = {
    "contents": "write",
    "pull_requests": "write",
    "issues": "write",
    "actions": "write",
    "checks": "read",
    "statuses": "read",
    "metadata": "read",
}
# only for the install check, which reads the line repo's protection settings
SETTINGS_PERMISSIONS: dict[str, str] = {"administration": "read", "metadata": "read"}


class GitHubUnavailable(Exception):  # noqa: N818 - name fixed by the plan
    """GitHub did not answer, or answered 5xx, after the retries."""


@dataclass(frozen=True)
class UnitToken:
    token: str
    expires_at: str
    repos: tuple[str, ...]
    permissions: dict[str, str]


@dataclass(frozen=True)
class AdminCheck:
    login: str | None
    admin: bool
    signed_in: bool


def _parse_time(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


class GitHubApp:
    """Every GitHub call control makes. `http` carries the base URL (`https://api.github.com`)."""

    def __init__(
        self,
        http: httpx.Client,
        app_id: str,
        pem: str,
        clock: Callable[[], datetime],
        *,
        line_repo: str | None = None,
        runs_repo: str | None = None,
        system_repo: str | None = None,
    ) -> None:
        self._http = http
        self._app_id = app_id
        self._pem = pem
        self._clock = clock
        self.line_repo = line_repo or (
            (os.environ.get("CASTLINE_REPOS") or "").split(",")[0].strip() or None
        )
        self.runs_repo = runs_repo or os.environ.get("CPLAT_RUNS_REPO")
        self.system_repo = system_repo or os.environ.get("CASTLINE_SYSTEM_REPO")
        self._control: tuple[str, datetime] | None = None

    # ----- raw access
    def app_jwt(self) -> str:
        now = self._clock()
        claims = {
            "iat": int((now - timedelta(seconds=60)).timestamp()),
            "exp": int((now + JWT_LIFETIME - timedelta(seconds=60)).timestamp()),
            "iss": str(self._app_id),
        }
        return jwt.encode(claims, self._pem, algorithm="RS256")

    def api(
        self,
        method: str,
        path: str,
        *,
        token: str | None = None,
        json: Any = None,
        params: dict[str, Any] | None = None,
    ) -> httpx.Response:
        """One REST call (30 s); `token` None means the App JWT. 4xx answers are returned."""
        last = "no answer"
        for _ in range(RETRIES + 1):
            headers = {
                "Authorization": f"Bearer {token or self.app_jwt()}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
            }
            try:
                response = self._http.request(
                    method,
                    path,
                    headers=headers,
                    json=json,
                    params=params,
                    timeout=TIMEOUT_SECONDS,
                )
            except httpx.TransportError as exc:
                last = f"{type(exc).__name__}: {exc}"
                continue
            if response.status_code >= 500:
                last = f"HTTP {response.status_code}"
                continue
            return response
        raise GitHubUnavailable(f"GitHub unavailable: {method} {path}: {last}")

    def get_all(self, path: str, *, token: str | None = None, key: str | None = None) -> list[Any]:
        """All pages of a list endpoint; `key` names the list in an object answer."""
        items: list[Any] = []
        page = 1
        while True:
            response = self.api("GET", path, token=token, params={"per_page": 100, "page": page})
            if response.status_code != 200:
                raise GitHubUnavailable(f"GitHub answered {response.status_code} for GET {path}")
            data = response.json()
            batch = data[key] if key else data
            items.extend(batch)
            if len(batch) < 100:
                return items
            page += 1

    # ----- installations
    def installed_on(self, repo: str) -> bool:
        """Whether the App is installed on `repo`; an answer other than yes or no is an error."""
        response = self.api("GET", f"/repos/{repo}/installation")
        if response.status_code not in (200, 404):
            raise GitHubUnavailable(
                f"GitHub answered {response.status_code} for the installation on {repo}"
            )
        return response.status_code == 200

    def installation_id(self, repo: str) -> int:
        response = self.api("GET", f"/repos/{repo}/installation")
        if response.status_code != 200:
            raise GitHubUnavailable(f"the GitHub App is not installed on {repo}")
        return int(response.json()["id"])

    def _mint(self, repo: str, names: list[str], permissions: dict[str, str]) -> dict[str, Any]:
        response = self.api(
            "POST",
            f"/app/installations/{self.installation_id(repo)}/access_tokens",
            json={"repositories": names, "permissions": permissions},
        )
        if response.status_code != 201:
            raise GitHubUnavailable(f"GitHub refused the token: {response.status_code}")
        data: dict[str, Any] = response.json()
        return data

    def control_token(self) -> str:
        """Token for line repo, run store and, where the App is installed on it, the system repo;
        cached until 10 min before expiry."""
        now = self._clock()
        if self._control and now < self._control[1] - REFRESH_MARGIN:
            return self._control[0]
        if not self.line_repo:
            raise ValueError("the line repo must be configured")
        # an unset run store or system repo must not stop the install check's other checks
        configured = [r for r in (self.line_repo, self.runs_repo) if r]
        # one repo without the App and GitHub refuses the whole token (422); an environment's App
        # need not be able to write to the repo that decides what runs in prod
        if self.system_repo and self.installed_on(self.system_repo):
            configured.append(self.system_repo)
        names = [r.split("/", 1)[1] for r in configured]
        data = self._mint(self.line_repo, list(dict.fromkeys(names)), CONTROL_PERMISSIONS)
        self._control = (data["token"], _parse_time(data["expires_at"]))
        return str(data["token"])

    def settings_token(self, repo: str) -> str:
        """Token that only reads `repo`'s settings; never cached, never given to cplat or a unit."""
        data = self._mint(repo, [repo.split("/", 1)[1]], SETTINGS_PERMISSIONS)
        return str(data["token"])

    def unit_token(self, repo: str) -> UnitToken:
        """Token for exactly `repo`; refuses the run store and the system repo (ValueError)."""
        if repo in (self.runs_repo, self.system_repo):
            raise ValueError(f"no unit token for {repo}")
        permissions = dict(UNIT_PERMISSIONS)
        data = self._mint(repo, [repo.split("/", 1)[1]], permissions)
        return UnitToken(
            token=data["token"],
            expires_at=data["expires_at"],
            repos=(repo,),
            permissions=permissions,
        )

    # ----- owner sign-in
    def user_admin(self, token: str, repo: str) -> AdminCheck:
        """Who the token is and whether that user has admin on `repo`."""
        user = self.api("GET", "/user", token=token)
        if user.status_code in (401, 403):
            return AdminCheck(None, False, False)
        if user.status_code != 200:
            raise GitHubUnavailable(f"GitHub answered {user.status_code} for GET /user")
        login = user.json().get("login")
        response = self.api("GET", f"/repos/{repo}", token=token)
        if response.status_code in (401, 403, 404):
            return AdminCheck(login, False, True)
        if response.status_code != 200:
            raise GitHubUnavailable(f"GitHub answered {response.status_code} for GET /repos/{repo}")
        admin = bool((response.json().get("permissions") or {}).get("admin"))
        return AdminCheck(login, admin, True)
