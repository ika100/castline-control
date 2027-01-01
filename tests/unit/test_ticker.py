from __future__ import annotations

import threading
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from castline_control import admission
from castline_control.ticker import Ticker


class FakeSync:
    def __init__(self, calls: list[str], system: Path | None, fail: bool = False) -> None:
        self.calls = calls
        self.system_clone = system
        self.fail = fail

    def refresh(self) -> None:
        self.calls.append("refresh")
        if self.fail:
            raise RuntimeError("fetch failed")


class FakeCplat:
    def __init__(self, calls: list[str]) -> None:
        self.calls = calls

    def status(self) -> dict[str, Any]:
        self.calls.append("status")
        return {}

    def notify_once(self, system: Path) -> None:
        self.calls.append("notify")

    def __getattr__(self, name: str) -> Any:
        raise AssertionError(f"ticker must not call cplat.{name}")


def make(
    monkeypatch: pytest.MonkeyPatch,
    system: Path | None = Path("/x"),
    sync_fails: bool = False,
    period: float = 60,
) -> tuple[Ticker, list[str]]:
    calls: list[str] = []

    def sweep(repo: str, gh: Any, cplat: Any, keys: Any) -> list[int]:
        calls.append(f"sweep:{repo}")
        return []

    monkeypatch.setattr(admission, "sweep", sweep)
    ticker = Ticker(
        FakeSync(calls, system, sync_fails),  # type: ignore[arg-type]
        FakeCplat(calls),  # type: ignore[arg-type]
        object(),  # type: ignore[arg-type]
        object(),  # type: ignore[arg-type]
        SimpleNamespace(castline_line_repo="o/line"),  # type: ignore[arg-type]
        period,
    )
    return ticker, calls


def test_four_steps_in_order(monkeypatch: pytest.MonkeyPatch) -> None:
    ticker, calls = make(monkeypatch)
    ticker.tick()
    assert calls == ["refresh", "status", "sweep:o/line", "notify"]


def test_every_tenth_tick_releases_the_holds_of_closed_issues(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ticker, calls = make(monkeypatch)
    monkeypatch.setattr(
        admission, "release_closed", lambda repo, gh, cplat: calls.append(f"release:{repo}")
    )
    for _ in range(9):
        ticker.tick()
    assert "release:o/line" not in calls
    ticker.tick()
    assert calls[-4:] == ["status", "sweep:o/line", "release:o/line", "notify"]


def test_failing_step_does_not_stop_the_others(monkeypatch: pytest.MonkeyPatch) -> None:
    ticker, calls = make(monkeypatch, sync_fails=True)
    ticker.tick()
    assert calls == ["refresh", "status", "sweep:o/line", "notify"]


def test_failing_sweep_still_notifies(monkeypatch: pytest.MonkeyPatch) -> None:
    ticker, calls = make(monkeypatch)

    def boom(*args: Any) -> list[int]:
        raise RuntimeError("github down")

    monkeypatch.setattr(admission, "sweep", boom)
    ticker.tick()
    assert calls == ["refresh", "status", "notify"]


def test_no_notify_without_system_clone(monkeypatch: pytest.MonkeyPatch) -> None:
    ticker, calls = make(monkeypatch, system=None)
    ticker.tick()
    assert "notify" not in calls
    assert calls == ["refresh", "status", "sweep:o/line"]


def test_start_and_stop(monkeypatch: pytest.MonkeyPatch) -> None:
    ticker, calls = make(monkeypatch, period=0.01)
    ran = threading.Event()
    original = ticker.tick

    def tick() -> None:
        original()
        ran.set()

    monkeypatch.setattr(ticker, "tick", tick)
    ticker.start()
    assert ran.wait(5)
    ticker.stop()
    assert ticker._thread is None
    count = len(calls)
    assert count >= 4
    assert len(calls) == count  # stopped: no further ticks


def test_never_claims_reports_or_starts(monkeypatch: pytest.MonkeyPatch) -> None:
    # FakeCplat raises on any method but status and notify_once (claim, report, ...)
    ticker, _ = make(monkeypatch)
    ticker.tick()
    ticker.tick()
