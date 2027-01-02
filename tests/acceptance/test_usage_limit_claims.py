"""Acceptance tests AC-002.3 (the dispatcher's start holds reach the worker unchanged), AC-002.5 (an old
reading opens one unit; the image pins the release with the fix) and AC-002.6 (the budget policy agrees with
the install before every claim). The dispatcher is the fake of `usage_support`."""

# ruff: noqa: E501
from __future__ import annotations

from pathlib import Path

import pytest
from acceptance_support import claim_doc
from usage_support import (
    FIRST_READING,
    NEW_READING,
    POLICY_REASON,
    PlanDispatcher,
    api_world,
    claim_call,
    dockerfile_ref,
    holds,
    plan_doc,
    status,
    sub_world,
)

ROOT = Path(__file__).resolve().parents[2]

WINDOW = "plan window 83 % >= 80 %"
WEEKLY = "weekly usage 60 % is ahead of the pace 40 %"
LIMIT = "usage limit until 16:30 UTC"


def _quiet(world):
    """No budget need, and no notification of any kind."""
    assert [n for n in status(world)["needs"] if n["kind"] == "budget"] == []
    assert "notify" not in world.dispatcher.verbs()


# ----- AC-002.3


@pytest.mark.parametrize(
    ("plan", "reason"),
    [
        (plan_doc(five_used=83.0, hold=WINDOW), WINDOW),
        (plan_doc(week_used=60.0, pace=40.0, hold=WEEKLY), WEEKLY),
        (
            plan_doc(source="limit", hold=LIMIT, limit_until="2026-12-24T16:30:00+00:00"),
            LIMIT,
        ),
    ],
)
def test_a_start_hold_answers_204_with_its_reason_and_ends_without_a_restart(
    build_world, plan, reason
):  # AC-002.3
    world = sub_world(build_world, PlanDispatcher(plan=plan))
    world.dispatcher.null_reason = reason
    r = claim_call(world)
    assert r.status_code == 204
    assert r.headers["X-Castline-Reason"] == reason
    assert holds(world).keys() == {reason}
    _quiet(world)
    # the hold ends in the dispatcher: the next claim is handed out, nothing in control changed
    world.dispatcher.plan = plan_doc()
    world.dispatcher.next_claims = [claim_doc(12)]
    again = claim_call(world)
    assert again.status_code == 200
    assert len(world.dispatcher.calls_of("dispatch claim")) == 2
    assert holds(world) == {}
    _quiet(world)


def test_no_reading_yet_hands_out_exactly_one_of_two_ready_units(build_world):  # AC-002.3
    plan = plan_doc(
        source="unknown",
        read_at=None,
        five_used=None,
        week_used=None,
        pace=None,
        first_reading=True,
    )
    world = sub_world(build_world, PlanDispatcher(plan=plan))
    world.dispatcher.null_reason = FIRST_READING
    world.dispatcher.next_claims = [claim_doc(12), None]
    first = claim_call(world, "castline-worker-1")
    second = claim_call(world, "castline-worker-2")
    assert first.status_code == 200
    assert second.status_code == 204
    assert second.headers["X-Castline-Reason"] == FIRST_READING
    assert holds(world) == {FIRST_READING: None}
    assert [s["state"] for s in status(world)["slots"]].count("building") == 1
    _quiet(world)


# ----- AC-002.5


def test_an_old_reading_without_calibration_opens_one_unit_and_holds_the_other(
    build_world,
):  # AC-002.5
    plan = plan_doc(source="reading", read_at="2026-12-24T11:15:00+00:00", new_reading=True)
    world = sub_world(build_world, PlanDispatcher(plan=plan))
    world.dispatcher.held = [{"item": "#13", "reason": "budget", "detail": NEW_READING}]
    world.dispatcher.null_reason = NEW_READING
    world.dispatcher.next_claims = [claim_doc(12), None]
    first = claim_call(world, "castline-worker-1")
    second = claim_call(world, "castline-worker-2")
    assert first.status_code == 200
    assert second.status_code == 204
    assert (
        second.headers["X-Castline-Reason"] == NEW_READING
    )  # exactly as the dispatcher printed it
    doc = status(world)
    assert {h["reason"] for h in doc["start_holds"]} == {NEW_READING}
    assert doc["plan_usage"]["age_minutes"] == 45
    _quiet(world)


def test_a_running_usage_limit_keeps_both_units_back_on_an_old_reading(build_world):  # AC-002.5
    plan = plan_doc(
        source="limit",
        read_at="2026-12-24T11:15:00+00:00",
        new_reading=True,
        hold=LIMIT,
        limit_until="2026-12-24T16:30:00+00:00",
    )
    world = sub_world(build_world, PlanDispatcher(plan=plan))
    world.dispatcher.held = [{"item": "#13", "reason": "budget", "detail": NEW_READING}]
    world.dispatcher.null_reason = LIMIT
    one = claim_call(world, "castline-worker-1")
    two = claim_call(world, "castline-worker-2")
    assert (one.status_code, two.status_code) == (204, 204)
    assert one.headers["X-Castline-Reason"] == LIMIT
    assert two.headers["X-Castline-Reason"] == LIMIT
    assert holds(world)[LIMIT] == "2026-12-24T16:30:00Z"
    _quiet(world)


def test_the_image_pins_the_first_release_with_the_fix_of_issue_1795():  # AC-002.5
    assert dockerfile_ref(ROOT) == "v6.3.0"


# ----- AC-002.6


def _mismatch_cases():
    calm = plan_doc()
    return {
        "subscription, line repo not in mode plan": ("sub", PlanDispatcher.cost_mode(None)),
        "subscription with a daily cap": ("sub", PlanDispatcher(plan=calm, limit_usd=20.0)),
        "subscription with a monthly cap": (
            "sub",
            _with(PlanDispatcher(plan=calm), month_limit_usd=100.0),
        ),
        "subscription with a token cap": (
            "sub",
            _with(PlanDispatcher(plan=calm), token_limit=1000),
        ),
        "api key with a plan object": ("api", PlanDispatcher(plan=calm, limit_usd=20.0)),
        "api key with another daily limit": ("api", PlanDispatcher.cost_mode(10.0)),
        "api key without a daily limit": ("api", PlanDispatcher.cost_mode(None)),
    }


def _with(dispatcher, **attrs):
    for name, value in attrs.items():
        setattr(dispatcher, name, value)
    return dispatcher


@pytest.mark.parametrize("case", list(_mismatch_cases()))
def test_a_disagreeing_policy_answers_204_and_runs_no_claim_command(build_world, case):  # AC-002.6
    mode, dispatcher = _mismatch_cases()[case]
    world = (sub_world if mode == "sub" else api_world)(build_world, dispatcher)
    running = world.dispatcher.build(11)
    world.dispatcher.next_claims = [claim_doc(12)]
    r = claim_call(world)
    assert r.status_code == 204
    assert r.headers["X-Castline-Reason"] == POLICY_REASON
    assert world.dispatcher.calls_of("dispatch claim") == []
    assert world.dispatcher.next_claims == [claim_doc(12)]  # nothing was handed out
    # running units run to their end, and control changed nothing
    assert [c["claim_id"] for c in world.dispatcher.remote] == [running["claim_id"]]
    assert not {"dispatch pause", "dispatch hold", "dispatch answer"} & set(
        world.dispatcher.verbs()
    )
    # status lists the hold; the owner's call reads the policy afresh
    assert holds(world)[POLICY_REASON] is None
    # control never writes the line repo's policy file
    assert [r for r in world.gh.requests if r.method in ("PUT", "PATCH", "DELETE")] == []


def test_without_an_auth_mode_nothing_is_handed_out_and_the_reason_is_the_policy_one(
    build_world,
):  # AC-002.6
    world = build_world(
        drop=("CASTLINE_CLAUDE_AUTH", "CASTLINE_DAILY_BUDGET_USD"), runner=PlanDispatcher()
    )
    world.dispatcher.next_claims = [claim_doc(12)]
    r = claim_call(world)
    assert r.status_code == 204
    assert r.headers["X-Castline-Reason"] == POLICY_REASON
    assert world.dispatcher.calls_of("dispatch claim") == []
    assert holds(world)[POLICY_REASON] is None


def test_the_owners_status_follows_a_corrected_policy_at_once(build_world):  # AC-002.6
    world = sub_world(build_world, PlanDispatcher.cost_mode(None))
    assert POLICY_REASON in holds(world)
    world.dispatcher.plan = plan_doc()  # the owner corrected .platform/dispatch.yml on main
    assert holds(world) == {}


def test_a_corrected_policy_counts_for_the_claims_after_the_gate_reuse_of_60_seconds(
    build_world,
):  # AC-002.6
    try:
        from castline_control.budget_policy import PolicyGate
    except ImportError as exc:
        raise AssertionError(f"control has no PolicyGate: {exc}") from exc
    world = sub_world(build_world, PlanDispatcher.cost_mode(None))
    now = [1000.0]
    world.app.state.policy_gate = PolicyGate(
        world.dispatcher._status, world.settings, monotonic=lambda: now[0]
    )
    r = claim_call(world)
    assert r.status_code == 204
    assert r.headers["X-Castline-Reason"] == POLICY_REASON
    assert world.dispatcher.calls_of("dispatch claim") == []
    world.dispatcher.plan = plan_doc()  # the owner corrected .platform/dispatch.yml on main
    world.dispatcher.next_claims = [claim_doc(12)]
    now[0] += (
        61.0  # the gate's reuse of one status has ended: a later claim reads the policy afresh
    )
    again = claim_call(world)
    assert again.status_code == 200, (again.status_code, again.headers.get("X-Castline-Reason"))
    assert len(world.dispatcher.calls_of("dispatch claim")) == 1


@pytest.mark.parametrize("mode", ["sub", "api"])
def test_an_agreeing_policy_hands_out_the_claim_unchanged(build_world, mode):  # AC-002.6
    if mode == "sub":
        world = sub_world(build_world, PlanDispatcher(plan=plan_doc()))
    else:
        world = api_world(build_world, PlanDispatcher.cost_mode(20.0))
    world.dispatcher.next_claims = [claim_doc(12)]
    r = claim_call(world)
    assert r.status_code == 200
    assert r.json()["claim_id"] == "issue-12.1-5f2a9c1e"
    assert len(world.dispatcher.calls_of("dispatch claim")) == 1
    assert holds(world) == {}
