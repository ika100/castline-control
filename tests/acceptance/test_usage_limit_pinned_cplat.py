"""Acceptance tests AC-002.4, against the REAL `cplat` of the image (the `pinned_cplat` fixture, never a fake):
the readings of an outcome reach the dispatcher unchanged and status shows them as the newest reading; a
`usage-limit` outcome holds every hand-off until its `reset_at` (60 minutes when null), does not count as a
lost attempt, and the next claim for the unit resumes its branch at the reported head.

The GitHub side (fake `gh`, local bare origin, `castline-admit` stub) is `real_line_support`.
"""

# ruff: noqa: E501
from __future__ import annotations

import json
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from acceptance_support import LINE
from real_line_support import RealLine
from usage_support import SUB_DROP, SUB_ENV, claim_call, status

POLL_SECONDS = 0.5
WAIT_SECONDS = 90.0


@dataclass
class Line:
    world: Any
    real: RealLine


@pytest.fixture
def line(pinned_cplat, build_world, tmp_path, monkeypatch, pem) -> Line:
    from castline_control.runner import SubprocessRunner

    real = RealLine(tmp_path, monkeypatch, pem, tmp_path / "state")
    world = build_world(
        env=SUB_ENV,
        drop=SUB_DROP,
        runner=SubprocessRunner(),
        clock=lambda: datetime.now(UTC),
    )
    return Line(world, real)


def _iso(when: datetime) -> str:
    return when.astimezone(UTC).isoformat(timespec="seconds")


def _parse(text: str) -> datetime:
    parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _claim(line: Line) -> dict[str, Any]:
    r = claim_call(line.world)
    assert r.status_code == 200, (r.status_code, r.headers.get("X-Castline-Reason"), r.text)
    doc: dict[str, Any] = r.json()
    return doc


def _outcome(claim: dict[str, Any], name: str, **over: Any) -> dict[str, Any]:
    """The outcome document of spec 265, as the build command writes it."""
    doc: dict[str, Any] = {
        "schema": 1,
        "claim_id": claim["claim_id"],
        "unit": claim["unit"],
        "admission_value": claim["admission_value"],
        "outcome": name,
        "head_commit": None,
        "pull_request": None,
        "usage": {
            "tokens": {"input": 40000, "output": 2000, "cache_read": 0, "cache_write": 0},
            "by_model": {},
            "model": "claude-sonnet-5-5",
            "cost_usd": None,
            "complete": True,  # as every real session reports; an incomplete one holds starts that day
        },
        "readings": None,
        "reset_at": None,
        "escalation": None,
        "run_record": [],
        "ended_at": _iso(datetime.now(UTC)),
    }
    doc.update(over)
    return doc


def _post(line: Line, doc: dict[str, Any]):
    # the claim's own admission value: a later claim may be for another issue than #12
    headers = {
        "Authorization": line.world.claim_headers()["Authorization"],
        "X-Castline-Admission-Value": doc["admission_value"],
        "Content-Type": "application/json",
    }
    return line.world.client.post(
        f"/v1/claims/{doc['claim_id']}/outcome", content=json.dumps(doc), headers=headers
    )


def _readings(used5: int, used7: int) -> dict[str, Any]:
    at = int(time.time())
    return {
        "five_hour": [{"at": at, "used": used5, "resets_at": at + 2 * 3600}],
        "seven_day": [{"at": at, "used": used7, "resets_at": at + 3 * 86400}],
    }


def test_the_readings_of_an_outcome_reach_the_dispatcher_as_the_newest_reading(line):  # AC-002.4
    claim = _claim(line)
    assert claim["admission_value"] == line.world.admission_value("issue-12")
    done = _post(line, _outcome(claim, "done", readings=_readings(37, 21)))
    assert done.status_code == 200, done.text
    assert done.json() == {"result": "reported"}
    usage = status(line.world)["plan_usage"]
    assert usage is not None
    assert usage["source"] == "reading"
    assert usage["five_hour"]["used_percent"] == 37
    assert usage["week"]["used_percent"] == 21
    assert usage["age_minutes"] in (0, 1)
    assert (
        abs((_parse(usage["five_hour"]["resets_at"]) - datetime.now(UTC)).total_seconds() - 7200)
        < 120
    )


def test_a_newer_reading_replaces_the_older_one(line):  # AC-002.4
    claim = _claim(line)
    first = _post(line, _outcome(claim, "done", readings=_readings(37, 21)))
    assert first.status_code == 200, first.text
    line.real.issue(13)
    second_claim = _claim(line)
    second = _post(line, _outcome(second_claim, "done", readings=_readings(52, 25)))
    assert second.status_code == 200, second.text
    usage = status(line.world)["plan_usage"]
    assert usage["five_hour"]["used_percent"] == 52
    assert usage["week"]["used_percent"] == 25


@pytest.mark.parametrize("seconds", [3600, None])
def test_a_usage_limit_outcome_holds_every_hand_off_until_its_reset(line, seconds):  # AC-002.4
    line.real.issue(13)
    claim = _claim(line)
    head = line.real.push_branch(claim["branch"], "checkpoint.txt")
    reset = None if seconds is None else _iso(datetime.now(UTC) + timedelta(seconds=seconds))
    done = _post(line, _outcome(claim, "usage-limit", head_commit=head, reset_at=reset))
    assert done.status_code == 200, done.text
    assert done.json() == {"result": "reported"}
    # nothing is handed out, to either slot, while the limit runs
    for worker in ("castline-worker-1", "castline-worker-2"):
        r = claim_call(line.world, worker)
        assert r.status_code == 204, (r.status_code, r.text)
        assert r.headers["X-Castline-Reason"]
    doc = status(line.world)
    until = [h["until"] for h in doc["start_holds"] if h["until"] is not None]
    assert until, doc["start_holds"]
    expected = _parse(reset) if reset else datetime.now(UTC) + timedelta(minutes=60)
    assert abs((_parse(until[0]) - expected).total_seconds()) < (5 if reset else 300)
    # the interrupted unit is not a lost attempt: no `stuck` need, and no budget need or notification
    assert [n for n in doc["needs"] if n["kind"] in ("stuck", "budget")] == []


def test_the_next_claim_after_the_limit_resumes_the_unit_at_the_reported_head(line):  # AC-002.4
    claim = _claim(line)
    head = line.real.push_branch(claim["branch"], "checkpoint.txt")
    reset = _iso(datetime.now(UTC) + timedelta(seconds=8))
    done = _post(line, _outcome(claim, "usage-limit", head_commit=head, reset_at=reset))
    assert done.status_code == 200, done.text
    assert claim_call(line.world).status_code == 204  # the limit still runs
    holds = [h for h in status(line.world)["start_holds"] if h["until"] is not None]
    assert holds and abs((_parse(holds[0]["until"]) - _parse(reset)).total_seconds()) < 5
    resumed = _wait_for_claim(line)
    assert resumed["resume"] is True
    assert resumed["branch"] == claim["branch"]
    assert resumed["resume_commit"] == head
    assert resumed["item"] == claim["item"]
    assert [n for n in status(line.world)["needs"] if n["kind"] == "stuck"] == []
    assert LINE in resumed["repo"]
    # not a lost attempt: a unit lost twice becomes a `stuck` need and is never handed out again
    # (AC-001.5), so a second usage limit would end it if the first had counted as a loss
    second_reset = _iso(datetime.now(UTC) + timedelta(seconds=6))
    second = _post(line, _outcome(resumed, "usage-limit", head_commit=head, reset_at=second_reset))
    assert second.status_code == 200, second.text
    third = _wait_for_claim(line)
    assert third["resume"] is True
    assert third["branch"] == claim["branch"]
    assert third["resume_commit"] == head
    assert third["item"] == claim["item"]
    assert [n for n in status(line.world)["needs"] if n["kind"] == "stuck"] == []


def _wait_for_claim(line: Line) -> dict[str, Any]:
    deadline = time.monotonic() + WAIT_SECONDS
    while time.monotonic() < deadline:
        r = claim_call(line.world)
        if r.status_code == 200:
            doc: dict[str, Any] = r.json()
            return doc
        time.sleep(POLL_SECONDS)
    raise AssertionError("no claim was handed out after the reset")
