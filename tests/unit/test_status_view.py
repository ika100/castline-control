from datetime import UTC, datetime
from typing import Any

from castline_control import status_view
from castline_control.settings import Settings
from castline_control.slot_labels import SlotLabels
from castline_control.worker_reports import Report

NOW = datetime(2026, 12, 24, 12, 0, tzinfo=UTC)
REPO = "o/r"


def _settings(**kw: Any) -> Settings:
    return Settings(castline_repos=REPO, **kw)


def _status(**kw: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "paused": None,
        "slots": {"total": 2, "remote": []},
        "cost": {"limit_usd": 20.0, "used_usd": 3.2},
        "tokens": {"unknown": []},
    }
    return {**base, **kw}


def _build(status: dict[str, Any], needs: list[dict[str, Any]] | None = None, **kw: Any):
    labels = kw.pop("labels", None)
    reports = kw.pop("reports", [])
    return status_view.build(
        status,
        {"items": needs or []},
        reports,
        kw.pop("settings", _settings()),
        lambda: NOW,
        labels,
    )


def test_idle_line() -> None:
    doc = _build(_status())
    assert doc["line_state"] == "running"
    assert [s["state"] for s in doc["slots"]] == ["idle", "idle"]
    assert doc["budget"] == {
        "daily_usd": 20.0,
        "used_usd": 3.2,
        "usage_unknown": False,
        "resets_at": "2026-12-25T00:00:00Z",
        "reached": False,
    }
    assert doc["needs"] == []


def test_building_slot_with_label_and_utc_times() -> None:
    remote = [
        {
            "slot": 2,
            "claim_id": "issue-12.1-aa",
            "phase": "building",
            "repo": REPO,
            "item": "issue-12",
            "claimed_at": "2026-12-24T11:00:00+01:00",
            "lease_expires_at": "2026-12-24T14:00:00Z",
        }
    ]
    labels = SlotLabels()
    labels.set("issue-12.1-aa", "w1")
    reports = [Report("w1", "2026-12-24T11:55:00Z", {})]
    doc = _build(_status(slots={"total": 2, "remote": remote}), labels=labels, reports=reports)
    assert doc["slots"][0]["state"] == "idle"
    assert doc["slots"][1] == {
        "worker_id": "w1",
        "state": "building",
        "claim_id": "issue-12.1-aa",
        "item_id": "o/r#12",
        "since": "2026-12-24T10:00:00Z",
        "lease_expires_at": "2026-12-24T14:00:00Z",
        "worker_lost": False,
    }


def test_a_building_unit_whose_worker_is_gone() -> None:
    def lost(claimed: str, labels: SlotLabels | None, *reporting: str) -> bool:
        claim = {"slot": 1, "claim_id": "c1", "phase": "building", "item": "#1"}
        status = _status(slots={"total": 1, "remote": [{**claim, "claimed_at": claimed}]})
        reports = [Report(w, "2026-12-24T11:59:00Z", {}) for w in reporting]
        return bool(_build(status, labels=labels, reports=reports)["slots"][0]["worker_lost"])

    labels = SlotLabels()
    labels.set("c1", "w1")
    old, new = "2026-12-24T11:30:00Z", "2026-12-24T11:40:00Z"
    assert lost(old, labels, "w1", "w2") is False
    assert lost(old, labels, "w2") is True  # no report for 25 minutes
    assert lost(new, labels, "w2") is False  # its first report may still come
    assert lost(old, None) is False
    assert lost(old, SlotLabels()) is False  # worker not known
    labels.asks_for_work("w1")
    assert lost(new, labels, "w1") is True


def test_line_state() -> None:
    building = {"slots": {"remote": [{"phase": "building"}]}}
    assert status_view.line_state({"paused": None, **building}) == "running"
    assert status_view.line_state({"paused": {"since": "x"}, **building}) == "paused"
    assert status_view.line_state({"paused": {"since": "x"}, "slots": {"remote": []}}) == (
        "paused, drained"
    )


def test_needs_filtered_to_line_repo_budget_any() -> None:
    needs = [
        {"kind": "escalation", "reason": "a", "since": "s", "object": {"repo": REPO, "issue": 3}},
        {"kind": "hold", "reason": "b", "since": "s", "object": {"repo": "x/y", "issue": 4}},
        {"kind": "budget", "reason": "c", "since": "s", "object": {}},
        {"kind": "other", "reason": "d", "since": "s", "object": {"repo": REPO}},
    ]
    doc = _build(_status(), needs)
    assert [(n["kind"], n["item_id"], n["waits_for_answer"]) for n in doc["needs"]] == [
        ("escalation", "o/r#3", True),
        ("budget", None, False),
    ]
    assert doc["budget"]["reached"] is True


def test_budget_reached_by_usage_and_unknown_and_no_limit() -> None:
    assert _build(_status(cost={"limit_usd": 5, "used_usd": 5}))["budget"]["reached"] is True
    no_limit = _build(_status(cost={"limit_usd": None, "used_usd": 9}))["budget"]
    assert no_limit["daily_usd"] == 0.0
    assert no_limit["reached"] is False
    unknown = _build(_status(tokens={"unknown": ["x"]}))["budget"]
    assert unknown["usage_unknown"] is True


def test_credentials_window_and_unknown() -> None:
    def report(worker: str, expires: str | None) -> Report:
        return Report(worker, "t", {"claude_credential_expires_at": expires})

    reports = [
        report("soon", "2026-12-29T00:00:00Z"),
        report("late", "2027-03-01T00:00:00Z"),
        report("none", None),
        report("expired", "2026-12-01T00:00:00Z"),
    ]
    doc = _build(
        _status(), reports=reports, settings=_settings(castline_claude_expires_at="2027-06-01")
    )
    by_name = {c["name"]: c for c in doc["credentials"]}
    assert set(by_name) == {
        "claude credential (soon)",
        "claude credential (none)",
        "claude credential (expired)",
    }
    assert by_name["claude credential (none)"] == {
        "name": "claude credential (none)",
        "expires_at": None,
        "expiry_unknown": True,
    }
    assert by_name["claude credential (soon)"]["expires_at"] == "2026-12-29T00:00:00Z"


def test_control_credential_unknown_when_unset() -> None:
    [cred] = _build(_status())["credentials"]
    assert cred["name"] == "claude credential (control)"
    assert cred["expiry_unknown"] is True


def test_building_slot_as_the_dispatcher_prints_it() -> None:
    row = {"slot": 1, "claim_id": "issue-12.1-aa", "phase": "building", "item": "#12"}
    for status in (_status(repo=REPO), _status()):
        doc = _build({**status, "slots": {"total": 2, "remote": [row]}})
        assert doc["slots"][0]["item_id"] == "o/r#12"


def test_only_the_newest_escalation_of_an_item_is_listed() -> None:
    def stop(number: int, since: str, kind: str = "escalation") -> dict[str, Any]:
        obj = {"repo": REPO, "issue": number}
        return {"kind": kind, "reason": since, "since": since, "object": obj}

    needs = [
        stop(3, "2026-12-24T09:00:00Z"),
        stop(3, "2026-12-24T10:00:00Z"),
        stop(3, "2026-12-24T08:00:00Z", "hold"),
        stop(4, "2026-12-24T09:30:00Z"),
    ]
    listed = [(n["item_id"], n["kind"], n["reason"]) for n in _build(_status(), needs)["needs"]]
    assert listed == [
        ("o/r#3", "escalation", "2026-12-24T10:00:00Z"),
        ("o/r#3", "hold", "2026-12-24T08:00:00Z"),
        ("o/r#4", "escalation", "2026-12-24T09:30:00Z"),
    ]
    # answered and built again: its stop is over
    row = {"slot": 1, "claim_id": "issue-4.2-aa", "phase": "building", "item": "#4"}
    again = _build(_status(slots={"total": 2, "remote": [row]}), needs)
    assert "o/r#4" not in {n["item_id"] for n in again["needs"]}
