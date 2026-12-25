from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from castline_control.errors import install_handlers
from castline_control.github_app import GitHubApp
from castline_control.owner_auth import OwnerCache, bearer_token, require_owner
from castline_control.settings import Settings

SYSTEM = "o/system"


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 12, 24, 12, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now


def _app(handler: Any, clock: Clock) -> tuple[TestClient, list[str]]:
    seen: list[str] = []

    def wrapped(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.path)
        return handler(request)

    http = httpx.Client(transport=httpx.MockTransport(wrapped), base_url="https://api.github.com")
    app = FastAPI()
    install_handlers(app)
    app.state.settings = Settings(castline_system_repo=SYSTEM)
    app.state.github = GitHubApp(http, "1", "pem", clock, system_repo=SYSTEM)
    app.state.clock = clock

    @app.get("/guarded", dependencies=[Depends(require_owner)])
    def guarded() -> dict[str, bool]:
        return {"ok": True}

    return TestClient(app), seen


def _github(admin: bool = True, user_status: int = 200, repo_status: int = 200):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/user":
            if user_status != 200:
                return httpx.Response(user_status, json={})
            return httpx.Response(200, json={"login": "alice"})
        return httpx.Response(repo_status, json={"permissions": {"admin": admin}})

    return handler


@pytest.mark.parametrize("header", [None, "Basic abc", "Bearer", "Bearer  ", "token x"])
def test_missing_sign_in_is_401_without_github_call(header: str | None) -> None:
    client, seen = _app(_github(), Clock())
    r = client.get("/guarded", headers={"Authorization": header} if header else {})
    assert r.status_code == 401
    assert r.json()["detail"]["code"] == "github_signin_missing"
    assert "sign-in" in r.json()["detail"]["message"]
    assert seen == []


def test_token_github_rejects_is_401() -> None:
    client, _ = _app(_github(user_status=401), Clock())
    r = client.get("/guarded", headers={"Authorization": "Bearer t"})
    assert r.status_code == 401
    assert r.json()["detail"]["code"] == "github_signin_missing"


def test_non_admin_is_403_naming_user_and_repo() -> None:
    client, _ = _app(_github(admin=False), Clock())
    r = client.get("/guarded", headers={"Authorization": "Bearer t"})
    assert r.status_code == 403
    assert r.json()["detail"] == {
        "code": "admin_required",
        "message": f"alice lacks admin rights on {SYSTEM}",
    }


def test_repo_404_is_403() -> None:
    client, _ = _app(_github(repo_status=404), Clock())
    assert client.get("/guarded", headers={"Authorization": "Bearer t"}).status_code == 403


def test_github_unreachable_is_503() -> None:
    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down", request=request)

    client, _ = _app(down, Clock())
    r = client.get("/guarded", headers={"Authorization": "Bearer t"})
    assert r.status_code == 503
    assert r.json()["detail"]["code"] == "github_unavailable"


def test_admin_is_served_and_cached_for_60_seconds() -> None:
    clock = Clock()
    client, seen = _app(_github(), clock)
    headers = {"Authorization": "Bearer t"}
    assert client.get("/guarded", headers=headers).json() == {"ok": True}
    assert client.get("/guarded", headers=headers).status_code == 200
    assert seen == ["/user", f"/repos/{SYSTEM}"]
    clock.now += timedelta(seconds=61)
    assert client.get("/guarded", headers=headers).status_code == 200
    assert len(seen) == 4


def test_cache_is_keyed_by_token_hash() -> None:
    cache = OwnerCache()
    now = datetime(2026, 1, 1, tzinfo=UTC)
    from castline_control.github_app import AdminCheck

    cache.put("secret", now, AdminCheck("a", True, True))
    assert all("secret" not in k for k in cache._entries)
    assert cache.get("secret", now) is not None
    assert cache.get("other", now) is None


def test_bearer_token() -> None:
    assert bearer_token("Bearer abc") == "abc"
    assert bearer_token("bearer abc") == "abc"
    assert bearer_token(None) is None
