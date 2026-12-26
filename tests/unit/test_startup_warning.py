"""The lifespan warns `not_ready` with the names of what is missing, never a value."""

from __future__ import annotations

from pathlib import Path

import httpx
from fastapi.testclient import TestClient
from structlog.testing import capture_logs

from castline_control.main import create_app
from castline_control.settings import Settings

SECRET = "sk-secret-value-123"  # noqa: S105  # pragma: allowlist secret
KEY = "private-key-secret"  # pragma: allowlist secret


def _settings(tmp_path: Path, **kw: object) -> Settings:
    return Settings(
        castline_state_dir=tmp_path / "state",
        xdg_config_home=str(tmp_path / "xdg"),
        castline_tick_seconds=3600,
        **kw,  # type: ignore[arg-type]
    )


def _start(settings: Settings, background: bool = True) -> list[dict]:
    http = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(500)))
    with capture_logs() as logs:
        app = create_app(settings, http=http, background=background)
        with TestClient(app):
            pass
    return logs


def test_not_ready_logs_missing_names_without_values(tmp_path: Path) -> None:
    settings = _settings(
        tmp_path,
        castline_github_app_private_key=KEY,
        claude_code_oauth_token=SECRET,
    )
    expected = settings.missing()
    assert expected
    assert "CLAUDE_CODE_OAUTH_TOKEN" not in expected

    logs = _start(settings)

    warnings = [e for e in logs if e["event"] == "not_ready"]
    assert len(warnings) == 1
    assert warnings[0]["log_level"] == "warning"
    assert warnings[0]["missing"] == expected
    assert SECRET not in repr(logs)
    assert KEY not in repr(logs)


def test_not_ready_names_api_key_in_api_key_mode(tmp_path: Path) -> None:
    logs = _start(_settings(tmp_path, castline_claude_auth="api-key"))
    (warning,) = [e for e in logs if e["event"] == "not_ready"]
    assert "ANTHROPIC_API_KEY" in warning["missing"]
    assert "CLAUDE_CODE_OAUTH_TOKEN" not in warning["missing"]


def test_no_warning_without_background(tmp_path: Path) -> None:
    logs = _start(_settings(tmp_path), background=False)
    assert [e for e in logs if e["event"] == "not_ready"] == []
