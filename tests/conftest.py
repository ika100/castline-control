"""Shared fixtures: a configured app on a fake runner and GitHub, and the contract fixtures."""

from __future__ import annotations

import json
import os
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, NamedTuple
from urllib.parse import quote

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from castline_control import keys as keys_module
from castline_control.cplat import clone_path
from castline_control.main import create_app
from castline_control.settings import Settings
from scripts import pinned_cplat as pinned

LINE = "o/line"
SYSTEM = "o/system"
STORE = "o/store"
WORKER_TOKEN = "worker-secret"  # noqa: S105
NOW = datetime(2026, 12, 25, 10, 0, 0, tzinfo=UTC)
CLAIM_ID = "issue-12.1-5f2a9c1e"
ANSWER_ISSUE = 14


class _Result(NamedTuple):
    returncode: int | None
    stdout: str
    stderr: str


class FakeRunner:
    """A Runner that answers like a quiet dispatcher: nothing to claim, one issue waiting."""

    def run(self, args: Any, **_: Any) -> _Result:
        argv = [str(a) for a in args]
        if "claim" in argv:
            return _Result(0, json.dumps({"schema": 1, "claim": None, "reason": "none ready"}), "")
        if "report-claim" in argv:
            return _Result(0, "reported\n", "")
        if "status" in argv:
            doc = {
                "schema": 1,
                "repo": LINE,
                "paused": None,
                "slots": {"total": 2, "remote": []},
                "queue": [],
                "cost": {"limit_usd": 20.0, "used_usd": 0.0},
                "tokens": {"unknown": []},
            }
            return _Result(0, json.dumps(doc), "")
        if "needs" in argv:
            need = {
                "id": f"escalation:{LINE}:{ANSWER_ISSUE}:abc",
                "kind": "escalation",
                "reason": "needs a person",
                "since": "2026-12-25T09:00:00Z",
                "object": {"repo": LINE, "issue": ANSWER_ISSUE},
            }
            return _Result(0, json.dumps({"schema": 1, "items": [need]}), "")
        return _Result(0, "", "")


def _fake_github(request: httpx.Request) -> httpx.Response:
    path = request.url.path
    expires = (NOW + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    if path == "/user":
        return httpx.Response(200, json={"login": "owner"})
    if path == f"/repos/{SYSTEM}":
        return httpx.Response(200, json={"permissions": {"admin": True}})
    if re.fullmatch(r"/repos/[^/]+/[^/]+/installation", path):
        return httpx.Response(200, json={"id": 1})
    if path.startswith("/app/installations/") and path.endswith("/access_tokens"):
        return httpx.Response(201, json={"token": "ghs_fake", "expires_at": expires})
    if re.fullmatch(r"/repos/[^/]+/[^/]+/issues/\d+", path):
        return httpx.Response(200, json={"number": ANSWER_ISSUE})
    if request.method == "POST" and re.fullmatch(r"/repos/[^/]+/[^/]+/issues/\d+/comments", path):
        return httpx.Response(201, json={"id": 1})
    return httpx.Response(404, json={"message": "Not Found"})


@pytest.fixture(scope="session")
def app_pem() -> str:
    """A throwaway RSA key standing in for the GitHub App's private key."""
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()


@pytest.fixture()
def pinned_cplat(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> pinned.PinnedCplat:
    """The real `cplat` of the Dockerfile's sdlc-foundry release, first on PATH (ADR-002)."""
    try:
        found = pinned.ensure(Path(__file__).resolve().parents[1])
    except RuntimeError as error:
        pytest.fail(str(error))  # never a skip: a gate that checked nothing must fail
    monkeypatch.setenv("PATH", f"{found.bin_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("CPLAT_PLATFORM", str(found.platform))
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    return found


@pytest.fixture()
def castline_settings(tmp_path: Path, app_pem: str) -> Settings:
    """A fully configured Settings whose state directory holds the line clone."""
    settings = Settings(
        castline_repos=LINE,
        castline_system_repo=SYSTEM,
        cplat_runs_repo=STORE,
        castline_github_app_id="4242",
        castline_github_app_private_key=app_pem,
        castline_worker_auth=WORKER_TOKEN,
        castline_claude_auth="api-key",
        castline_daily_budget_usd="20",
        anthropic_api_key="claude-api-key",  # noqa: S106
        castline_state_dir=tmp_path / "state",
    )
    (clone_path(settings, LINE) / ".git").mkdir(parents=True)
    return settings


@pytest.fixture()
def configured_app(castline_settings: Settings) -> FastAPI:
    """The app wired to a fake runner and fake GitHub; no clone and no ticker."""
    return create_app(
        castline_settings,
        runner=FakeRunner(),
        http=httpx.Client(
            base_url="https://api.github.com", transport=httpx.MockTransport(_fake_github)
        ),
        clock=lambda: NOW,
        background=False,
    )


@pytest.fixture()
def client(configured_app: FastAPI) -> TestClient:
    """A TestClient for the configured application."""
    return TestClient(configured_app)


# ----- contract fixtures (contract/<plan_id>.json)

_WORKER_PATHS = ("/v1/slots/claim", "/v1/claims/", "/v1/workers/")


def _admission(app: FastAPI) -> str:
    return keys_module.admission_value(app.state.keys, LINE, "issue-12")


@pytest.fixture()
def contract_base() -> Any:
    """endpoint -> a valid request body."""

    def base(endpoint: str) -> dict[str, Any]:
        if endpoint == "POST /v1/slots/claim":
            return {"worker_id": "castline-worker-1"}
        if endpoint == "POST /v1/claims/{claim_id}/outcome":
            return {"schema": 1, "outcome": "done", "claim_id": CLAIM_ID, "admission_value": None}
        if endpoint == "POST /v1/workers/{worker_id}/checks":
            return {
                "sdlc_foundry_version": "v6.0.0",
                "checks": [{"name": "git", "status": "ok", "fix": None}],
            }
        if endpoint == "POST /v1/items/{item_id}/answer":
            return {"text": "go ahead"}
        return {}

    return base


@pytest.fixture()
def contract_send(configured_app: FastAPI, client: TestClient) -> Any:
    """(endpoint, body) -> (status, json or text), with the auth each endpoint needs.

    The engine names a list item field `checks[].fix`; the adapter below sends it as the item
    of `checks` and reports FastAPI's `loc` in that form. The at-limit `admission_value` is
    replaced by the held value (a 4096-character value is never the claim's own); only values
    past the limit stay as sent, so the 422 of the length rule is still exercised.
    """
    admission = _admission(configured_app)

    def send(endpoint: str, body: dict[str, Any]) -> tuple[int, Any]:
        method, path = endpoint.split(" ", 1)
        body = dict(body)
        headers: dict[str, str] = {}
        if path.startswith(_WORKER_PATHS):
            headers["Authorization"] = f"Bearer {WORKER_TOKEN}"
        else:
            headers["Authorization"] = "Bearer admin-token"
        if "/outcome" in path:
            headers["X-Castline-Admission-Value"] = admission
            value = body.get("admission_value")
            if "admission_value" in body and (value is None or len(value) <= 4096):
                body["admission_value"] = admission
        nested = body.pop("checks[]", None)
        if isinstance(nested, dict):
            item = {"name": "git", "status": "ok", "fix": None, **nested}
            body["checks"] = [item]
        path = (
            path.replace("{claim_id}", CLAIM_ID)
            .replace("{worker_id}", "castline-worker-1")
            .replace("{item_id}", quote(f"{LINE}#{ANSWER_ISSUE}", safe=""))
        )
        response = client.request(method, path, json=body, headers=headers)
        try:
            answer: Any = response.json()
        except ValueError:
            return response.status_code, response.text
        if nested is not None and isinstance(answer, dict):
            for err in answer.get("detail") or []:
                loc = err.get("loc") if isinstance(err, dict) else None
                if isinstance(loc, list) and "checks" in loc:
                    i = loc.index("checks")
                    err["loc"] = [*loc[:i], "checks[]", *loc[i + 2 :]]
        return response.status_code, answer

    return send
