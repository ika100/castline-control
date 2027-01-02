"""Acceptance tests AC-002.1 (status of both auth modes) and AC-002.2 (plan usage of a subscription),
API and castline-ctl. The dispatcher is the fake of `usage_support`: it shows `plan`, `held` and `starts`
the way `cplat dispatch status --json` of the pinned release does."""

# ruff: noqa: E501
from __future__ import annotations

import json

import pytest
from acceptance_support import LINE, WORKER, claim_doc
from usage_support import (
    FIRST_READING,
    PlanDispatcher,
    api_world,
    build_or_fail,
    holds,
    plan_doc,
    status,
    sub_world,
)


@pytest.fixture
def world(request, build_world):
    """The world of the `ctl` fixture: a subscription install unless a test asks for another."""
    kind = getattr(request, "param", "sub")
    if kind == "api":
        return api_world(build_world)
    if kind == "none":
        return build_world(
            drop=("CASTLINE_CLAUDE_AUTH", "CASTLINE_DAILY_BUDGET_USD"), runner=PlanDispatcher()
        )
    return sub_world(build_world)


# ----- AC-002.1


@pytest.mark.parametrize("world", ["api"], indirect=True)
def test_status_api_key_shows_budget_and_no_plan_usage(world):  # AC-002.1
    doc = status(world)
    assert doc["schema"] == 2
    assert doc["auth_mode"] == "api-key"
    assert doc["line_state"] == "running"
    assert doc["budget"] == {
        "daily_usd": 20.0,
        "used_usd": 3.2,
        "usage_unknown": False,
        "resets_at": "2026-12-25T00:00:00Z",
        "reached": False,
    }
    assert doc["plan_usage"] is None
    assert doc["start_holds"] == []
    assert [s["state"] for s in doc["slots"]] == ["idle", "idle"]


def test_status_subscription_shows_plan_usage_and_no_budget(world):  # AC-002.1
    doc = status(world)
    assert doc["schema"] == 2
    assert doc["auth_mode"] == "subscription"
    assert doc["budget"] is None
    assert doc["plan_usage"] is not None
    assert doc["start_holds"] == []


def test_status_shows_slots_and_needs_as_before(world):  # AC-002.1
    world.dispatcher.next_claims = [claim_doc(12)]
    world.dispatcher.need("escalation", "spec is ambiguous", 16)
    world.client.post("/v1/slots/claim", json={"worker_id": "castline-worker-1"}, headers=WORKER)
    doc = status(world)
    assert doc["auth_mode"] == "subscription"
    assert [s["state"] for s in doc["slots"]].count("building") == 1
    assert [(n["kind"], n["reason"]) for n in doc["needs"]] == [("escalation", "spec is ambiguous")]


def test_status_without_auth_mode_has_neither_usage_line_and_control_is_not_ready(
    build_world,
):  # AC-002.1
    world = build_world(
        drop=("CASTLINE_CLAUDE_AUTH", "CASTLINE_DAILY_BUDGET_USD"), runner=PlanDispatcher()
    )
    doc = status(world)
    assert doc["schema"] == 2
    assert doc["auth_mode"] is None
    assert doc["budget"] is None
    assert doc["plan_usage"] is None
    assert world.client.get("/health").status_code == 200
    assert world.client.get("/ready").status_code == 503


def test_status_with_an_unknown_auth_mode_answers_with_null(build_world):  # AC-002.1
    world = build_or_fail(
        build_world,
        env={"CASTLINE_CLAUDE_AUTH": "oauth"},
        drop=("CASTLINE_DAILY_BUDGET_USD",),
        runner=PlanDispatcher(),
    )
    doc = status(world)
    assert doc["auth_mode"] is None
    assert doc["budget"] is None
    assert doc["plan_usage"] is None


def test_status_lists_paused_hold_without_end(build_world):  # AC-002.1
    world = api_world(build_world)
    world.dispatcher.paused = {"since": "2026-12-24T11:00:00Z"}
    assert holds(world) == {"paused": None}


def test_status_lists_budget_hold_until_midnight_utc(build_world):  # AC-002.1
    world = api_world(build_world)
    world.dispatcher.used_usd = 21.0
    world.dispatcher.need("budget", "daily budget of $20.00 reached", None)
    doc = status(world)
    assert [n["kind"] for n in doc["needs"]] == ["budget"]
    assert doc["budget"]["reached"] is True
    assert {h["reason"]: h["until"] for h in doc["start_holds"]} == {
        "budget": "2026-12-25T00:00:00Z"
    }


def test_status_lists_the_dispatchers_own_budget_hold_texts(build_world):  # AC-002.1
    world = api_world(build_world)
    world.dispatcher.held = [
        {"item": "#12", "reason": "budget", "detail": "usage unknown: issue-12.1"},
        {"item": "#13", "reason": "other", "detail": "waits for #12"},
    ]
    assert holds(world) == {"usage unknown: issue-12.1": None}


def test_status_start_holds_keep_their_order_and_repeat_nothing(build_world):  # AC-002.1
    world = sub_world(build_world)
    world.dispatcher.paused = {"since": "2026-12-24T11:00:00Z"}
    world.dispatcher.plan = plan_doc(five_used=83.0, hold="plan window 83 % >= 80 %")
    world.dispatcher.held = [
        {"item": "#12", "reason": "budget", "detail": "plan window 83 % >= 80 %"}
    ]
    reasons = [h["reason"] for h in status(world)["start_holds"]]
    assert reasons == ["paused", "plan window 83 % >= 80 %"]


@pytest.mark.parametrize("world", ["api"], indirect=True)
def test_ctl_status_api_key_prints_budget_line_and_no_plan_usage(world, ctl):  # AC-002.1
    code, out = ctl("status")
    assert code == 0
    lines = out.splitlines()
    assert lines[0] == "line: running"
    assert lines[1] == "claude auth: api-key"
    assert "budget: $3.20 of $20.00 today, resets 2026-12-25T00:00:00Z" in lines
    assert "holds: none" in lines
    assert "plan usage:" not in out


@pytest.mark.parametrize("world", ["none"], indirect=True)
def test_ctl_status_without_auth_mode_says_so_and_prints_no_usage_line(world, ctl):  # AC-002.1
    code, out = ctl("status")
    assert code == 0
    lines = out.splitlines()
    assert lines[1] == "claude auth: not set (run castline check)"
    assert "plan usage:" not in out
    assert "budget:" not in out


def test_ctl_status_json_prints_the_schema_2_document(world, ctl):  # AC-002.1
    code, out = ctl("status", "--json")
    assert code == 0
    doc = json.loads(out)
    assert doc["schema"] == 2
    assert doc["auth_mode"] == "subscription"
    assert doc == status(world)


def _report_expiry(world, worker_id, expires):
    body = {
        "sdlc_foundry_version": "6.3.0",
        "checks": [],
        "claude_credential_expires_at": expires,
    }
    r = world.client.post(f"/v1/workers/{worker_id}/checks", json=body, headers=WORKER)
    assert r.status_code == 204, r.text


@pytest.mark.parametrize(("building", "expected"), [(False, "paused, drained"), (True, "paused")])
def test_status_line_state_tells_paused_from_paused_and_drained(
    world, building, expected
):  # AC-002.1
    if building:
        world.dispatcher.build(12)
    world.dispatcher.paused = {"since": "2026-12-24T11:00:00Z"}
    doc = status(world)
    assert doc["schema"] == 2
    assert doc["line_state"] == expected


def test_status_lists_a_building_slot_with_its_unit_and_since(world):  # AC-002.1
    world.dispatcher.next_claims = [claim_doc(12)]
    r = world.client.post(
        "/v1/slots/claim", json={"worker_id": "castline-worker-1"}, headers=WORKER
    )
    assert r.status_code == 200
    doc = status(world)
    assert doc["auth_mode"] == "subscription"
    building = [s for s in doc["slots"] if s["state"] == "building"]
    assert len(building) == 1
    assert building[0]["item_id"] == f"{LINE}#12"
    assert building[0]["since"] == "2026-12-24T10:00:00Z"
    idle = [s for s in doc["slots"] if s["state"] == "idle"]
    assert [s["since"] for s in idle] == [None]


def test_status_lists_credentials_expiring_within_14_days_or_unknown(world):  # AC-002.1
    _report_expiry(world, "w-soon", "2026-12-29T00:00:00Z")
    _report_expiry(world, "w-late", "2027-03-01T00:00:00Z")
    _report_expiry(world, "w-unknown", None)
    doc = status(world)
    assert doc["auth_mode"] == "subscription"
    creds = {c["name"]: c for c in doc["credentials"]}
    assert creds["claude credential (w-soon)"] == {
        "name": "claude credential (w-soon)",
        "expires_at": "2026-12-29T00:00:00Z",
        "expiry_unknown": False,
    }
    assert creds["claude credential (w-unknown)"]["expiry_unknown"] is True
    assert creds["claude credential (w-unknown)"]["expires_at"] is None
    assert creds["claude credential (control)"]["expiry_unknown"] is True
    assert "claude credential (w-late)" not in creds


def test_ctl_status_text_prints_slots_needs_and_credentials(world, ctl):  # AC-002.1
    world.dispatcher.build(12, slot=2)
    world.dispatcher.need("escalation", "spec is ambiguous", 14)
    _report_expiry(world, "w-soon", "2026-12-29T00:00:00Z")
    code, out = ctl("status")
    assert code == 0
    lines = out.splitlines()
    assert lines[:3] == ["line: running", "claude auth: subscription", "slot 1: idle"]
    assert lines[3].startswith(
        f"slot 2: building {LINE}#12 since 2026-12-24T10:00:00Z (lease until 14:00:00Z"
    )
    assert "needs:" in lines
    assert any(
        ln.strip().startswith(f"escalation {LINE}#14: spec is ambiguous")
        and f"castline answer {LINE}#14 <text>" in ln
        for ln in lines
    )
    assert "credentials:" in lines
    assert any("claude credential (control): expiry unknown" in ln for ln in lines)
    assert any("claude credential (w-soon): expires 2026-12-29T00:00:00Z" in ln for ln in lines)


@pytest.mark.parametrize(("building", "expected"), [(False, "paused, drained"), (True, "paused")])
def test_ctl_status_text_prints_the_line_state_and_the_paused_hold(
    world, ctl, building, expected
):  # AC-002.1
    if building:
        world.dispatcher.build(12)
    world.dispatcher.paused = {"since": "2026-12-24T11:00:00Z"}
    code, out = ctl("status")
    assert code == 0
    lines = out.splitlines()
    assert lines[0] == f"line: {expected}"
    assert lines[1] == "claude auth: subscription"
    assert "holds:" in lines
    assert "  paused" in lines


def test_ctl_status_without_needs_or_holds_says_none(world, ctl):  # AC-002.1
    code, out = ctl("status")
    assert code == 0
    lines = out.splitlines()
    assert lines[1] == "claude auth: subscription"
    assert "needs: none" in lines
    assert "holds: none" in lines


# ----- AC-002.2


def test_plan_usage_maps_the_plan_object_of_the_dispatcher(world):  # AC-002.2
    world.dispatcher.plan = plan_doc(five_used=83.0, week_used=41.0, pace=46.0)
    assert status(world)["plan_usage"] == {
        "source": "reading",
        "read_at": "2026-12-24T11:56:00Z",
        "age_minutes": 4,
        "five_hour": {
            "used_percent": 83.0,
            "stop_percent": 80.0,
            "resets_at": "2026-12-24T15:45:00Z",
        },
        "week": {
            "used_percent": 41.0,
            "pace_percent": 46.0,
            "target_percent": 92.0,
            "resets_at": "2026-12-28T00:00:00Z",
        },
    }


def test_plan_usage_marks_an_estimate(world):  # AC-002.2
    world.dispatcher.plan = plan_doc(source="estimate", read_at="2026-12-24T11:20:00+00:00")
    usage = status(world)["plan_usage"]
    assert usage["source"] == "estimate"
    assert usage["age_minutes"] == 40


def test_plan_usage_maps_the_limit_source_to_usage_limit_message(world):  # AC-002.2
    world.dispatcher.plan = plan_doc(
        source="limit",
        hold="usage limit until 16:30 UTC",
        limit_until="2026-12-24T16:30:00+00:00",
    )
    assert status(world)["plan_usage"]["source"] == "usage-limit message"


def test_plan_usage_without_a_reading_is_unknown_with_null_fields(world):  # AC-002.2
    world.dispatcher.plan = plan_doc(
        source="unknown",
        read_at=None,
        five_used=None,
        week_used=None,
        pace=None,
        first_reading=True,
    )
    usage = status(world)["plan_usage"]
    assert usage["source"] == "unknown"
    assert usage["read_at"] is None
    assert usage["age_minutes"] is None
    assert usage["five_hour"]["used_percent"] is None
    assert usage["week"]["used_percent"] is None
    assert usage["week"]["pace_percent"] is None
    assert holds(world) == {FIRST_READING: None}


def test_window_stop_hold_names_the_five_hour_reset(world):  # AC-002.2
    world.dispatcher.plan = plan_doc(five_used=83.0, hold="plan window 83 % >= 80 %")
    assert holds(world) == {"plan window 83 % >= 80 %": "2026-12-24T15:45:00Z"}


def test_weekly_stop_hold_names_the_weekly_reset(world):  # AC-002.2
    world.dispatcher.plan = plan_doc(
        five_used=30.0,
        week_used=60.0,
        pace=40.0,
        hold="weekly usage 60 % is ahead of the pace 40 %",
    )
    assert holds(world) == {"weekly usage 60 % is ahead of the pace 40 %": "2026-12-28T00:00:00Z"}


def test_usage_limit_hold_names_its_end_time_before_any_reset(world):  # AC-002.2
    world.dispatcher.plan = plan_doc(
        source="limit",
        five_used=83.0,
        hold="usage limit until 16:30 UTC",
        limit_until="2026-12-24T16:30:00+00:00",
    )
    assert holds(world) == {"usage limit until 16:30 UTC": "2026-12-24T16:30:00Z"}


def test_plan_usage_is_null_when_the_line_repo_is_not_in_mode_plan(world):  # AC-002.2
    world.dispatcher.plan = None
    world.dispatcher.limit_usd = 20.0
    doc = status(world)
    assert doc["plan_usage"] is None
    assert doc["budget"] is None


def test_ctl_status_prints_the_plan_usage_line_and_the_hold_with_its_end(world, ctl):  # AC-002.2
    world.dispatcher.plan = plan_doc(five_used=83.0, hold="plan window 83 % >= 80 %")
    code, out = ctl("status")
    assert code == 0
    lines = out.splitlines()
    assert lines[0] == "line: running"
    assert lines[1] == "claude auth: subscription"
    assert (
        "plan usage: 5h 83 % (stop 80 %, resets 15:45 UTC), week 41 % (pace 46 %, target 92 %, resets Mon 00:00 UTC), reading 4 min old"
        in lines
    )
    assert "holds:" in lines
    assert "  plan window 83 % >= 80 % (until Thu 15:45 UTC)" in lines
    assert "$" not in out
    assert "budget:" not in out


@pytest.mark.parametrize(
    ("plan", "expected"),
    [
        (
            plan_doc(source="estimate", read_at="2026-12-24T11:20:00+00:00"),
            "estimate from a reading 40 min old",
        ),
        (
            plan_doc(
                source="limit",
                hold="usage limit until 16:30 UTC",
                limit_until="2026-12-24T16:30:00+00:00",
            ),
            "usage-limit message",
        ),
        (
            plan_doc(
                source="unknown",
                read_at=None,
                five_used=None,
                week_used=None,
                pace=None,
                first_reading=True,
            ),
            "no reading yet",
        ),
    ],
)
def test_ctl_status_names_the_source_and_prints_no_dollar_figure(
    world, ctl, plan, expected
):  # AC-002.2
    world.dispatcher.plan = plan
    code, out = ctl("status")
    assert code == 0
    usage = [ln for ln in out.splitlines() if ln.startswith("plan usage:")]
    assert len(usage) == 1
    assert expected in usage[0]
    assert "$" not in out


def test_ctl_status_prints_unknown_percent_as_a_question_mark_and_leaves_out_a_null_pace(
    world, ctl
):  # AC-002.2
    world.dispatcher.plan = plan_doc(
        source="unknown",
        read_at=None,
        five_used=None,
        week_used=None,
        pace=None,
        first_reading=True,
    )
    _, out = ctl("status")
    found = [ln for ln in out.splitlines() if ln.startswith("plan usage:")]
    assert len(found) == 1, out
    usage = found[0]
    assert "5h ? %" in usage
    assert "week ? %" in usage
    assert "pace" not in usage


def test_ctl_status_says_why_there_is_no_plan_usage(world, ctl):  # AC-002.2
    world.dispatcher.plan = None
    world.dispatcher.limit_usd = 20.0
    code, out = ctl("status")
    assert code == 0
    assert "plan usage: not available (the line repo's budget is not mode plan)" in out.splitlines()
    assert "$" not in out
