from pathlib import Path

import pytest

from castline_control.settings import REQUIRED, Settings


def test_missing_lists_all_required(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in REQUIRED:
        monkeypatch.delenv(name, raising=False)
    assert Settings().missing() == list(REQUIRED)


def test_set_values_and_derived_paths(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    for name in REQUIRED:
        monkeypatch.setenv(name, "x")
    monkeypatch.setenv("CASTLINE_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("CASTLINE_TICK_SECONDS", "5")
    s = Settings()
    assert s.missing() == []
    assert s.castline_tick_seconds == 5
    assert s.xdg_state == tmp_path / "xdg-state"
    assert s.clones == tmp_path / "clones"
    assert s.workers == tmp_path / "workers"
    assert s.outcomes == tmp_path / "outcomes"


def test_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CASTLINE_STATE_DIR", raising=False)
    monkeypatch.delenv("CASTLINE_TICK_SECONDS", raising=False)
    s = Settings()
    assert s.castline_state_dir == Path("/var/lib/castline")
    assert s.castline_tick_seconds == 60


def _all_but_credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in REQUIRED:
        monkeypatch.setenv(name, "x")
    monkeypatch.delenv("CLAUDE_CODE_OAUTH_TOKEN", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("CASTLINE_CLAUDE_AUTH", raising=False)


def test_subscription_mode_needs_the_oauth_token(monkeypatch: pytest.MonkeyPatch) -> None:
    _all_but_credentials(monkeypatch)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    assert Settings().missing() == ["CLAUDE_CODE_OAUTH_TOKEN"]
    monkeypatch.setenv("CASTLINE_CLAUDE_AUTH", "subscription")
    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", "t")
    assert Settings().missing() == []


def test_api_key_mode_needs_the_api_key(monkeypatch: pytest.MonkeyPatch) -> None:
    _all_but_credentials(monkeypatch)
    monkeypatch.setenv("CASTLINE_CLAUDE_AUTH", "api-key")
    assert Settings().missing() == ["ANTHROPIC_API_KEY"]
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    assert Settings().missing() == []
