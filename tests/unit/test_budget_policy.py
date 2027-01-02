"""Unit tests of the budget policy comparison and the claim gate (AC-002.3, .5, .6, .8)."""

from __future__ import annotations

from typing import Any

import pytest

from castline_control.budget_policy import POLICY_REASON, PolicyGate, fix, mismatch
from castline_control.cplat import CplatError
from castline_control.settings import Settings


def status(
    plan: Any = None, day: Any = None, month: Any = None, tokens: Any = None
) -> dict[str, Any]:
    return {
        "plan": plan,
        "cost": {"limit_usd": day, "month_limit_usd": month},
        "tokens": {"limit": tokens},
    }


PLAN = {"window": "5h"}


def test_unset_mode_never_agrees() -> None:
    assert mismatch(status(PLAN), None, None) == "the Claude auth mode is not set"


def test_subscription_agrees_with_a_plan_and_no_caps() -> None:
    assert mismatch(status(PLAN), "subscription", None) is None


@pytest.mark.parametrize(
    ("doc", "text"),
    [
        (status(None), "the line repo's budget is not mode plan"),
        (status(PLAN, day=5), "the line repo's budget sets a daily, monthly or token cap"),
        (status(PLAN, month=50), "the line repo's budget sets a daily, monthly or token cap"),
        (status(PLAN, tokens=1000), "the line repo's budget sets a daily, monthly or token cap"),
    ],
)
def test_subscription_disagreements(doc: dict[str, Any], text: str) -> None:
    assert mismatch(doc, "subscription", None) == text


def test_api_key_agrees_within_tolerance() -> None:
    assert mismatch(status(day=10.0), "api-key", 10.0) is None
    assert mismatch(status(day=10.004), "api-key", 10.0) is None


def test_api_key_with_a_plan() -> None:
    assert mismatch(status(PLAN, day=10), "api-key", 10.0) == "the line repo's budget is mode plan"


def test_api_key_without_installed_budget() -> None:
    assert mismatch(status(day=10), "api-key", None) == "CASTLINE_DAILY_BUDGET_USD is not set"


def test_api_key_other_usd_per_day() -> None:
    assert (
        mismatch(status(day=12), "api-key", 10.0)
        == "the line repo's usd_per_day 12 is not the installed 10"
    )
    assert mismatch(status(day=10.01), "api-key", 10.0) is not None
    assert mismatch(status(), "api-key", 10.0) is not None


def test_fix_texts() -> None:
    assert fix("subscription", None, "o/l").endswith("in .platform/dispatch.yml of o/l")
    assert "usd_per_day: 7.5}" in fix("api-key", 7.5, "o/l")
    assert "usd_per_day: <daily budget>}" in fix("api-key", None, "o/l")
    assert fix(None, None, "o/l").startswith("set CASTLINE_CLAUDE_AUTH")


class Source:
    def __init__(self, doc: dict[str, Any]) -> None:
        self.doc = doc
        self.error: CplatError | None = None
        self.reads = 0

    def __call__(self) -> dict[str, Any]:
        self.reads += 1
        if self.error:
            raise self.error
        return self.doc


def gate(source: Source, now: list[float]) -> PolicyGate:
    settings = Settings(castline_claude_auth="subscription")
    return PolicyGate(source, settings, monotonic=lambda: now[0])


def test_status_is_reused_under_60_seconds_and_read_again_after() -> None:
    source, now = Source(status(None)), [0.0]
    g = gate(source, now)
    assert g.check() == POLICY_REASON
    now[0] = 59.0
    assert g.check() == POLICY_REASON
    assert source.reads == 1
    now[0] = 60.0
    g.check()
    assert source.reads == 2


def test_a_corrected_policy_is_seen_on_the_first_check_after_60_seconds() -> None:
    source, now = Source(status(None)), [0.0]
    g = gate(source, now)
    assert g.check() == POLICY_REASON
    source.doc = status(PLAN)
    now[0] = 30.0
    assert g.check() == POLICY_REASON
    now[0] = 61.0
    assert g.check() is None


def test_an_unreadable_status_raises_and_is_not_cached() -> None:
    source, now = Source(status(PLAN)), [0.0]
    source.error = CplatError("down", 1)
    g = gate(source, now)
    with pytest.raises(CplatError):
        g.check()
    source.error = None
    assert g.check() is None
