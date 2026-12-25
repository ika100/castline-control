"""CASTLINE_REPOS parsing and the notify.yaml written at startup."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from castline_control.cplat import call_env
from castline_control.notify_config import (
    ALL_EVENTS,
    INSTANT_EVENTS,
    NEVER_ON,
    notify_yaml,
    write_notify_config,
)
from castline_control.settings import Settings


def test_repos_parse_comma_separated() -> None:
    s = Settings(castline_repos=" a/one, b/two ,,", _env_file=None)
    assert s.repos == ["a/one", "b/two"]
    assert s.castline_line_repo == "a/one"


def test_one_repo_and_none() -> None:
    assert Settings(castline_repos="a/one", _env_file=None).castline_line_repo == "a/one"
    s = Settings(_env_file=None)
    assert s.repos == [] and s.castline_line_repo is None
    assert "CASTLINE_REPOS" in s.missing()


def test_repos_read_from_env(monkeypatch) -> None:
    monkeypatch.setenv("CASTLINE_REPOS", "a/one,b/two")
    assert Settings().repos == ["a/one", "b/two"]


def test_github_mode_writes_valid_file(tmp_path: Path) -> None:
    s = Settings(castline_notify="github", xdg_config_home=str(tmp_path), _env_file=None)
    path = write_notify_config(s)
    assert path == tmp_path / "sdlc-foundry" / "notify.yaml"
    doc = yaml.safe_load(path.read_text())
    assert doc["preset"] == "recommended"
    assert set(doc["events"]) == set(ALL_EVENTS)
    assert doc["events"]["approve"] == {"github": "instant", "slack": "off", "desktop": "off"}
    assert doc["events"]["promote"]["github"] == "off"
    assert "slack" not in doc


def test_slack_mode_adds_channel_and_never_the_webhook(tmp_path: Path) -> None:
    s = Settings(
        castline_notify="slack",
        slack_webhook_url="https://hooks.example/SECRET",
        xdg_config_home=str(tmp_path),
        _env_file=None,
    )
    path = write_notify_config(s)
    assert path is not None
    text = path.read_text()
    assert "SECRET" not in text
    doc = yaml.safe_load(text)
    assert doc["slack"] == {"channels": ["#castline"]}
    assert doc["events"]["stuck"]["slack"] == "instant"
    env = call_env(s, "tok", base={})
    assert env["CPLAT_SLACK_WEBHOOK_CASTLINE"] == "https://hooks.example/SECRET"


def test_no_write_cases(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    cfg = str(tmp_path)
    assert write_notify_config(Settings(xdg_config_home=cfg, _env_file=None)) is None
    assert write_notify_config(Settings(castline_notify="github", _env_file=None)) is None
    bad = Settings(castline_notify="sms", xdg_config_home=cfg, _env_file=None)
    assert write_notify_config(bad) is None
    no_hook = Settings(castline_notify="slack", xdg_config_home=cfg, _env_file=None)
    assert write_notify_config(no_hook) is None
    assert not (tmp_path / "sdlc-foundry").exists()


def test_unwritable_config_home_does_not_raise(tmp_path: Path) -> None:
    blocker = tmp_path / "file"
    blocker.write_text("x")
    s = Settings(castline_notify="github", xdg_config_home=str(blocker), _env_file=None)
    assert write_notify_config(s) is None


EXPECTED_INSTANT = {
    "approve",
    "answer",
    "escalation",
    "alert",
    "smoke",
    "review",
    "signal",
    "stuck",
    "hold",
    "budget",
}


def test_instant_events_per_channel() -> None:
    for mode in ("github", "slack"):
        events = yaml.safe_load(notify_yaml(mode))["events"]
        for channel in ("github", "slack", "desktop"):
            on = {e for e, cells in events.items() if cells[channel] == "instant"}
            if channel == "desktop" or (channel == "slack" and mode == "github"):
                assert on == set(), (mode, channel)
            else:
                assert on == EXPECTED_INSTANT, (mode, channel)
        assert not [e for e in events if "pause" in e]


@pytest.mark.parametrize("mode", ["github", "slack"])
def test_ac_001_8_events_per_mode(mode: str) -> None:
    events = yaml.safe_load(notify_yaml(mode))["events"]
    assert set(events) <= set(ALL_EVENTS)
    channels = ("github", "slack") if mode == "slack" else ("github",)
    for event in ("stuck", "hold", "budget"):
        for channel in channels:
            assert events[event][channel] == "instant", (event, channel)
    for event, cells in events.items():
        if event in NEVER_ON or any(w in event for w in ("pause", "start", "merge")):
            assert "instant" not in cells.values(), event
    assert not set(INSTANT_EVENTS) & set(NEVER_ON)


def test_yaml_passes_sdlc_foundry_values() -> None:
    doc = yaml.safe_load(notify_yaml("github"))
    for cells in doc["events"].values():
        assert set(cells) == {"github", "slack", "desktop"}
        assert set(cells.values()) <= {"off", "instant"}
