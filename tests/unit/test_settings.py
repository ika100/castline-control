from pathlib import Path

import pytest

from castline_control.settings import REQUIRED, Settings


def test_missing_lists_all_required(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (*REQUIRED, "CASTLINE_CLAUDE_AUTH", "ANTHROPIC_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    expected = ["CASTLINE_CLAUDE_AUTH" if n == "CLAUDE_CODE_OAUTH_TOKEN" else n for n in REQUIRED]
    assert Settings().missing() == expected


def test_set_values_and_derived_paths(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    for name in REQUIRED:
        monkeypatch.setenv(name, "x")
    monkeypatch.setenv("CASTLINE_CLAUDE_AUTH", "subscription")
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
    monkeypatch.delenv("CASTLINE_CLAUDE_AUTH", raising=False)
    monkeypatch.delenv("CASTLINE_DAILY_BUDGET_USD", raising=False)
    s = Settings()
    assert s.castline_state_dir == Path("/var/lib/castline")
    assert s.castline_tick_seconds == 60
    assert s.auth_mode is None
    assert s.daily_budget_usd is None


def _all_but_credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in REQUIRED:
        monkeypatch.setenv(name, "x")
    monkeypatch.delenv("CLAUDE_CODE_OAUTH_TOKEN", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("CASTLINE_CLAUDE_AUTH", raising=False)


def test_no_mode_is_missing_and_lists_no_credential(monkeypatch: pytest.MonkeyPatch) -> None:
    _all_but_credentials(monkeypatch)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", "t")
    assert Settings().missing() == ["CASTLINE_CLAUDE_AUTH"]


def test_subscription_mode_needs_the_oauth_token(monkeypatch: pytest.MonkeyPatch) -> None:
    _all_but_credentials(monkeypatch)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    monkeypatch.setenv("CASTLINE_CLAUDE_AUTH", "subscription")
    assert Settings().auth_mode == "subscription"
    assert Settings().missing() == ["CLAUDE_CODE_OAUTH_TOKEN"]
    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", "t")
    assert Settings().missing() == []


def test_api_key_mode_needs_the_api_key(monkeypatch: pytest.MonkeyPatch) -> None:
    _all_but_credentials(monkeypatch)
    monkeypatch.setenv("CASTLINE_CLAUDE_AUTH", "api-key")
    assert Settings().auth_mode == "api-key"
    assert Settings().missing() == ["ANTHROPIC_API_KEY"]
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    assert Settings().missing() == []


def test_mode_is_trimmed_and_lower_cased(monkeypatch: pytest.MonkeyPatch) -> None:
    _all_but_credentials(monkeypatch)
    monkeypatch.setenv("CASTLINE_CLAUDE_AUTH", "API-KEY ")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    assert Settings().auth_mode == "api-key"
    assert Settings().missing() == []


def test_bogus_mode_is_none_and_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    _all_but_credentials(monkeypatch)
    monkeypatch.setenv("CASTLINE_CLAUDE_AUTH", "bogus")
    assert Settings().auth_mode is None
    assert Settings().missing() == ["CASTLINE_CLAUDE_AUTH"]


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("20", 20.0), (" 12.5 ", 12.5), ("0", None), ("-3", None), ("abc", None), ("inf", None),
     ("nan", None), ("", None)],
)  # fmt: skip
def test_daily_budget_is_positive_and_finite(
    monkeypatch: pytest.MonkeyPatch, raw: str, expected: float | None
) -> None:
    monkeypatch.setenv("CASTLINE_DAILY_BUDGET_USD", raw)
    assert Settings().daily_budget_usd == expected


def test_daily_budget_is_not_a_readiness_key(monkeypatch: pytest.MonkeyPatch) -> None:
    _all_but_credentials(monkeypatch)
    monkeypatch.setenv("CASTLINE_CLAUDE_AUTH", "api-key")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    monkeypatch.delenv("CASTLINE_DAILY_BUDGET_USD", raising=False)
    assert Settings().missing() == []
