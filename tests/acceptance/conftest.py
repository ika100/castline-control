"""Fixtures of the acceptance tests of spec 001 (own file: tests/conftest.py belongs to the coders)."""

# ruff: noqa: E501
from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
import pytest
from acceptance_support import (
    APP_ID_ENV,
    LINE,
    NOW,
    STORE,
    SYSTEM,
    WORKER_TOKEN,
    FakeDispatcher,
    FakeGitHub,
)
from fastapi.testclient import TestClient

_ENV_UNSET = ("CASTLINE_CLAUDE_EXPIRES_AT", "XDG_CONFIG_HOME")


@pytest.fixture(scope="session")
def pem() -> str:
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()


@dataclass
class World:
    app: Any
    client: TestClient
    dispatcher: FakeDispatcher
    gh: FakeGitHub
    http: httpx.Client
    settings: Any
    pem: str
    state_dir: Path
    clock: Callable[[], Any]

    def keys(self) -> Any:
        from castline_control import keys

        return keys.derive(self.pem)

    def github_app(self) -> Any:
        from castline_control.github_app import GitHubApp

        return GitHubApp(self.http, APP_ID_ENV, self.pem, self.clock)

    def cplat(self) -> Any:
        from castline_control.cplat import Cplat

        return Cplat(self.dispatcher, self.settings, lambda: "ghs_control_token")

    def admission_value(self, item_key: str = "issue-12") -> str:
        from castline_control import keys

        return keys.admission_value(self.keys(), LINE, item_key)

    def claim_headers(self, item_key: str = "issue-12") -> dict[str, str]:
        return {
            "Authorization": f"Bearer {WORKER_TOKEN}",
            "X-Castline-Admission-Value": self.admission_value(item_key),
        }

    def gh_paths(self) -> list[str]:
        return [f"{r.method} {r.url.path}" for r in self.gh.requests]


@pytest.fixture
def build_world(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, pem: str) -> Callable[..., World]:
    def build(
        env: dict[str, str] | None = None,
        drop: tuple[str, ...] = (),
        gh: FakeGitHub | None = None,
        runner: Any | None = None,
        clock: Callable[[], Any] | None = None,
    ) -> World:
        values = {
            "CASTLINE_REPOS": LINE,
            "CASTLINE_SYSTEM_REPO": SYSTEM,
            "CPLAT_RUNS_REPO": STORE,
            "CASTLINE_GITHUB_APP_ID": APP_ID_ENV,
            "CASTLINE_GITHUB_APP_PRIVATE_KEY": pem,
            "CASTLINE_WORKER_AUTH": WORKER_TOKEN,
            "CLAUDE_CODE_OAUTH_TOKEN": "claude-token",
            "CASTLINE_STATE_DIR": str(tmp_path / "state"),
            # the default world is an API-key install with a daily budget of 20 USD (AC-002.8)
            "CASTLINE_CLAUDE_AUTH": "api-key",
            "CASTLINE_DAILY_BUDGET_USD": "20",
            "ANTHROPIC_API_KEY": "sk-ant-test",  # pragma: allowlist secret
            **(env or {}),
        }
        for k in _ENV_UNSET:
            monkeypatch.delenv(k, raising=False)
        for k, v in values.items():
            monkeypatch.setenv(k, v)
        for k in drop:
            monkeypatch.delenv(k, raising=False)

        from castline_control.main import create_app
        from castline_control.settings import Settings

        settings = Settings()
        dispatcher = runner if runner is not None else FakeDispatcher()
        fake_gh = gh or FakeGitHub()
        http = fake_gh.client()
        clock = clock or (lambda: NOW)
        app = create_app(settings, runner=dispatcher, http=http, clock=clock, background=False)
        return World(
            app=app,
            client=TestClient(app),
            dispatcher=dispatcher,
            gh=fake_gh,
            http=http,
            settings=settings,
            pem=pem,
            state_dir=tmp_path / "state",
            clock=clock,
        )

    return build


@pytest.fixture
def world(build_world: Callable[..., World]) -> World:
    return build_world()


@pytest.fixture
def ctl(
    world: World, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> Callable[..., Any]:
    """Run castline_control.ctl.main against the in-process app (httpx transport patched)."""

    state: dict[str, Any] = {"override": None}

    def handle(self: httpx.HTTPTransport, request: httpx.Request) -> httpx.Response:
        if state["override"] is not None:
            result = state["override"]
            if isinstance(result, Exception):
                raise result
            return result
        headers = {
            k: v for k, v in request.headers.items() if k.lower() not in ("host", "content-length")
        }
        resp = world.client.request(
            request.method,
            str(request.url.copy_with(scheme="http", host="testserver", port=None)),
            headers=headers,
            content=request.content,
        )
        out_headers = {
            k: v
            for k, v in resp.headers.items()
            if k.lower() not in ("content-encoding", "content-length")
        }
        return httpx.Response(
            resp.status_code, headers=out_headers, content=resp.content, request=request
        )

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", handle)
    monkeypatch.setenv("CASTLINE_CONTROL_URL", "http://localhost:8080")

    def run(*argv: str, token: str | None = "admin-token", override: Any = None) -> tuple[int, str]:
        from castline_control import ctl as ctl_module

        state["override"] = override
        if token is None:
            monkeypatch.delenv("CASTLINE_GITHUB_TOKEN", raising=False)
        else:
            monkeypatch.setenv("CASTLINE_GITHUB_TOKEN", token)
        capsys.readouterr()
        code = ctl_module.main(list(argv))
        captured = capsys.readouterr()
        return int(code or 0), captured.out + captured.err

    return run


def parse_json(text: str) -> Any:
    return json.loads(text)
