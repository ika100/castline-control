"""GitHub App client (AC-001.5, AC-001.9)."""

import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from castline_control.github_app import GitHubApp, GitHubUnavailable

LINE = "ika100/line"
STORE = "ika100/runs"
SYSTEM = "ika100/system"
NOW = datetime(2026, 12, 24, 12, 0, 0, tzinfo=UTC)


@pytest.fixture(scope="module")
def key() -> rsa.RSAPrivateKey:
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture(scope="module")
def pem(key: rsa.RSAPrivateKey) -> str:
    return key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()


class Clock:
    def __init__(self) -> None:
        self.now = NOW

    def __call__(self) -> datetime:
        return self.now


def make(
    pem: str, handler: Callable[[httpx.Request], httpx.Response], clock: Clock | None = None
) -> GitHubApp:
    http = httpx.Client(transport=httpx.MockTransport(handler), base_url="https://api.github.com")
    return GitHubApp(
        http,
        "123",
        pem,
        clock or Clock(),
        line_repo=LINE,
        runs_repo=STORE,
        system_repo=SYSTEM,
    )


def token_handler(
    seen: list[httpx.Request], expires: Callable[[], str] | None = None
) -> Callable[[httpx.Request], httpx.Response]:
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path.endswith("/installation"):
            return httpx.Response(200, json={"id": 77})
        assert request.url.path == "/app/installations/77/access_tokens"
        exp = expires() if expires else "2026-12-24T13:00:00Z"
        return httpx.Response(201, json={"token": f"ghs_{len(seen)}", "expires_at": exp})

    return handler


def test_jwt_is_rs256_ten_minutes(pem: str, key: rsa.RSAPrivateKey) -> None:
    app = make(pem, lambda r: httpx.Response(200))
    claims = jwt.decode(
        app.app_jwt(),
        key.public_key(),
        algorithms=["RS256"],
        options={"verify_exp": False, "verify_iat": False},
    )
    assert claims["iss"] == "123"
    assert claims["exp"] - claims["iat"] <= 600
    assert claims["exp"] > int(NOW.timestamp())


def test_unit_token_request_and_result(pem: str) -> None:
    seen: list[httpx.Request] = []
    app = make(pem, token_handler(seen))
    unit = app.unit_token(LINE)
    assert seen[0].url.path == f"/repos/{LINE}/installation"
    assert seen[0].headers["authorization"].startswith("Bearer ey")
    body = json.loads(seen[1].content)
    assert body == {
        "repositories": ["line"],
        "permissions": {
            "contents": "write",
            "pull_requests": "write",
            "actions": "write",
            "checks": "read",
            "statuses": "read",
            "metadata": "read",
        },
    }
    assert "workflows" not in body["permissions"]
    assert "administration" not in body["permissions"]
    assert unit.repos == (LINE,)
    assert unit.permissions == body["permissions"]
    assert unit.token == "ghs_2"
    assert unit.expires_at == "2026-12-24T13:00:00Z"


@pytest.mark.parametrize("repo", [STORE, SYSTEM])
def test_unit_token_refuses_store_and_system(pem: str, repo: str) -> None:
    seen: list[httpx.Request] = []
    app = make(pem, token_handler(seen))
    with pytest.raises(ValueError):
        app.unit_token(repo)
    assert seen == []


def test_unit_token_github_refusal(pem: str) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/installation"):
            return httpx.Response(200, json={"id": 77})
        return httpx.Response(422, json={"message": "no"})

    with pytest.raises(GitHubUnavailable):
        make(pem, handler).unit_token(LINE)


def test_control_token_without_the_app_on_the_system_repo(pem: str) -> None:
    """GitHub refuses a token that names a repo the App is not installed on (422)."""
    bodies: list[dict[str, list[str]]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == f"/repos/{SYSTEM}/installation":
            return httpx.Response(404, json={"message": "Not Found"})
        if request.url.path.endswith("/installation"):
            return httpx.Response(200, json={"id": 77})
        bodies.append(json.loads(request.content))
        if "system" in bodies[-1]["repositories"]:
            return httpx.Response(422, json={"message": "not accessible"})
        return httpx.Response(201, json={"token": "ghs_x", "expires_at": "2026-12-24T13:00:00Z"})

    assert make(pem, handler).control_token() == "ghs_x"
    assert [body["repositories"] for body in bodies] == [["line", "runs"]]


def test_control_token_unknown_answer_for_the_system_repo(pem: str) -> None:
    """A rate limit is no "not installed": the token would silently miss the system repo."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == f"/repos/{SYSTEM}/installation":
            return httpx.Response(403, json={"message": "rate limit"})
        if request.url.path.endswith("/installation"):
            return httpx.Response(200, json={"id": 77})
        return httpx.Response(201, json={"token": "ghs_x", "expires_at": "2026-12-24T13:00:00Z"})

    with pytest.raises(GitHubUnavailable, match="403"):
        make(pem, handler).control_token()


def test_settings_token_only_reads_the_line_repos_settings(pem: str) -> None:
    seen: list[httpx.Request] = []
    app = make(pem, token_handler(seen))
    assert app.settings_token(LINE) == "ghs_2"
    assert json.loads(seen[1].content) == {
        "repositories": ["line"],
        "permissions": {"administration": "read", "metadata": "read"},
    }


def test_control_token_scope_and_cache(pem: str) -> None:
    seen: list[httpx.Request] = []
    clock = Clock()
    app = make(pem, token_handler(seen), clock)
    first = app.control_token()
    body = json.loads(seen[2].content)
    assert body["repositories"] == ["line", "runs", "system"]
    assert body["permissions"]["metadata"] == "read"
    assert "workflows" not in body["permissions"]
    assert "administration" not in body["permissions"]
    assert app.control_token() == first
    assert len(seen) == 3  # app on the system repo?, installation id, token
    clock.now = NOW + timedelta(minutes=49)
    assert app.control_token() == first
    clock.now = NOW + timedelta(minutes=51)
    assert app.control_token() != first
    assert len(seen) == 6


def test_retries_connection_errors_then_succeeds(pem: str) -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls < 3:
            raise httpx.ConnectError("down", request=request)
        return httpx.Response(200, json={"ok": True})

    assert make(pem, handler).api("GET", "/app").json() == {"ok": True}
    assert calls == 3


def test_retries_5xx_then_unavailable(pem: str) -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(502)

    with pytest.raises(GitHubUnavailable):
        make(pem, handler).api("GET", "/app")
    assert calls == 3


def test_4xx_is_not_retried(pem: str) -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(404)

    assert make(pem, handler).api("GET", "/x").status_code == 404
    assert calls == 1


def test_get_all_paginates(pem: str) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        page = int(request.url.params["page"])
        count = 100 if page == 1 else 3
        return httpx.Response(200, json={"repositories": [{"n": page}] * count})

    assert len(make(pem, handler).get_all("/installation/repositories", key="repositories")) == 103


def user_handler(
    user: tuple[int, dict[str, object]], repo: tuple[int, dict[str, object]]
) -> Callable[[httpx.Request], httpx.Response]:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == "Bearer user-token"
        if request.url.path == "/user":
            return httpx.Response(user[0], json=user[1])
        assert request.url.path == f"/repos/{SYSTEM}"
        return httpx.Response(repo[0], json=repo[1])

    return handler


def test_user_admin_true(pem: str) -> None:
    h = user_handler((200, {"login": "eike"}), (200, {"permissions": {"admin": True}}))
    check = make(pem, h).user_admin("user-token", SYSTEM)
    assert (check.login, check.admin, check.signed_in) == ("eike", True, True)


@pytest.mark.parametrize(
    "repo", [(200, {"permissions": {"admin": False, "pull": True}}), (404, {"message": "nf"})]
)
def test_user_admin_false(pem: str, repo: tuple[int, dict[str, object]]) -> None:
    h = user_handler((200, {"login": "eike"}), repo)
    check = make(pem, h).user_admin("user-token", SYSTEM)
    assert (check.login, check.admin, check.signed_in) == ("eike", False, True)


def test_user_admin_bad_token(pem: str) -> None:
    h = user_handler((401, {"message": "Bad credentials"}), (200, {}))
    check = make(pem, h).user_admin("user-token", SYSTEM)
    assert (check.login, check.admin, check.signed_in) == (None, False, False)


def test_user_admin_github_down(pem: str) -> None:
    h = user_handler((503, {}), (200, {}))
    with pytest.raises(GitHubUnavailable):
        make(pem, h).user_admin("user-token", SYSTEM)
