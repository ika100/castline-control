"""AC-002.8 (guard): the behaviour of spec 001 still holds on an install whose Claude auth mode is set.

The acceptance tests of spec 001 build their world without `CASTLINE_CLAUDE_AUTH`; from this spec on control
has no default for it, so the same world is an API-key install (`CASTLINE_CLAUDE_AUTH=api-key`,
`CASTLINE_DAILY_BUDGET_USD=20`, `ANTHROPIC_API_KEY`) whose dispatcher shows `plan: null` and a daily limit of 20.
These tests pass before and after the build: they replay one flow per behaviour of spec 001 on that install.
"""

# ruff: noqa: E501
from __future__ import annotations

from urllib.parse import quote

from acceptance_support import LINE, NON_ADMIN, OWNER, WORKER, claim_doc
from usage_support import api_world

ISSUE_14 = quote(f"{LINE}#14", safe="")


def _world(build_world):
    world = api_world(build_world)
    world.dispatcher.limit_usd = 20.0
    return world


def _claim(world, worker_id="castline-worker-1"):
    return world.client.post("/v1/slots/claim", json={"worker_id": worker_id}, headers=WORKER)


def test_guard_claim_is_handed_out_unchanged_and_204_carries_the_reason(
    build_world,
):  # AC-002.8 (guard)
    world = _world(build_world)
    doc = claim_doc(12, branch="fix/issue-12")
    world.dispatcher.next_claims = [doc]
    r = _claim(world)
    assert r.status_code == 200
    assert r.json() == doc
    world.dispatcher.null_reason = "slots full"
    again = _claim(world, "castline-worker-2")
    assert again.status_code == 204
    assert again.headers["X-Castline-Reason"] == "slots full"


def test_guard_outcome_is_reported_unchanged_and_a_wrong_value_is_refused(
    build_world,
):  # AC-002.8 (guard)
    world = _world(build_world)
    world.dispatcher.build(12)
    body = {
        "schema": 1,
        "claim_id": "issue-12.1-5f2a9c1e",
        "outcome": "done",
        "admission_value": world.admission_value("issue-12"),
        "readings": None,
        "reset_at": None,
    }
    path = "/v1/claims/issue-12.1-5f2a9c1e/outcome"
    ok = world.client.post(path, json=body, headers=world.claim_headers("issue-12"))
    assert ok.status_code == 200
    assert ok.json() == {"result": "reported"}
    assert world.dispatcher.reported == [body]
    wrong = world.client.post(
        path, json=body, headers={**WORKER, "X-Castline-Admission-Value": "wrong"}
    )
    assert wrong.status_code == 403
    assert wrong.json()["detail"]["code"] == "claim_not_held"


def test_guard_unit_token_is_for_the_units_repo_only(build_world):  # AC-002.8 (guard)
    world = _world(build_world)
    doc = world.dispatcher.build(12)
    r = world.client.post(
        f"/v1/claims/{doc['claim_id']}/token",
        json={"worker_id": "castline-worker-1"},
        headers=world.claim_headers("issue-12"),
    )
    assert r.status_code == 201
    assert r.json()["repos"] == [LINE]
    assert r.json()["permissions"]["actions"] == "write"
    assert "workflows" not in r.json()["permissions"]


def test_guard_status_shows_the_daily_budget_of_the_api_key_install(
    build_world,
):  # AC-002.8 (guard)
    world = _world(build_world)
    world.dispatcher.build(12)
    doc = world.client.get("/v1/status", headers=OWNER).json()
    assert doc["line_state"] == "running"
    assert [s["state"] for s in doc["slots"]].count("building") == 1
    assert doc["budget"]["daily_usd"] == 20.0
    assert doc["budget"]["used_usd"] == 3.2
    assert doc["budget"]["reached"] is False


def test_guard_a_reached_budget_hands_out_nothing_and_shows_the_need(
    build_world,
):  # AC-002.8 (guard)
    world = _world(build_world)
    world.dispatcher.build(12)
    world.dispatcher.used_usd = 21.0
    world.dispatcher.null_reason = "budget"
    world.dispatcher.need("budget", "daily budget of $20.00 reached", None)
    r = _claim(world)
    assert r.status_code == 204
    assert r.headers["X-Castline-Reason"] == "budget"
    doc = world.client.get("/v1/status", headers=OWNER).json()
    assert doc["budget"]["reached"] is True
    assert [n["kind"] for n in doc["needs"]] == ["budget"]
    assert len(world.dispatcher.remote) == 1  # the running unit runs to its end


def test_guard_pause_and_resume(build_world):  # AC-002.8 (guard)
    world = _world(build_world)
    world.dispatcher.build(12)
    assert world.client.post("/v1/line/pause", headers=OWNER).json() == {"line_state": "paused"}
    (pause,) = world.dispatcher.calls_of("dispatch pause")
    assert "--drain" in pause
    assert world.client.post("/v1/line/resume", headers=OWNER).json() == {"line_state": "running"}


def test_guard_an_answer_reaches_the_dispatcher_and_an_unneeded_one_is_refused(
    build_world,
):  # AC-002.8 (guard)
    world = _world(build_world)
    world.dispatcher.need("escalation", "which option?", 14)
    ok = world.client.post(
        f"/v1/items/{ISSUE_14}/answer", json={"text": "the second"}, headers=OWNER
    )
    assert ok.status_code == 200
    assert ok.json() == {"item_id": f"{LINE}#14", "state": "answered"}
    (args,) = world.dispatcher.answers
    assert args[args.index("--answer") + 1] == "the second"
    other = world.client.post(
        f"/v1/items/{quote(f'{LINE}#99', safe='')}/answer", json={"text": "x"}, headers=OWNER
    )
    assert other.status_code in (404, 409)
    assert len(world.dispatcher.answers) == 1


def test_guard_owner_calls_need_a_sign_in_and_admin_rights(build_world):  # AC-002.8 (guard)
    world = _world(build_world)
    none = world.client.get("/v1/status")
    assert none.status_code == 401
    assert none.json()["detail"]["code"] == "github_signin_missing"
    user = world.client.post("/v1/line/pause", headers=NON_ADMIN)
    assert user.status_code == 403
    assert user.json()["detail"]["code"] == "admin_required"
    assert world.dispatcher.calls_of("dispatch pause") == []


def test_guard_the_install_check_passes_on_an_api_key_install(build_world):  # AC-002.8 (guard)
    world = _world(build_world)
    body = {
        "sdlc_foundry_version": "6.0.0",
        "checks": [{"name": "allowlisted host", "status": "ok", "fix": None}],
        "claude_credential_expires_at": "2027-06-01T00:00:00Z",
    }
    assert world.client.post("/v1/workers/w1/checks", json=body, headers=WORKER).status_code == 204
    doc = world.client.get("/v1/check", headers=OWNER).json()
    assert doc["passed"] is True, doc
