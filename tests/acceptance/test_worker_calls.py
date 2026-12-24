"""Acceptance tests AC-001.3 (claim, outcome pass-through), AC-001.4 (lease, restart) and AC-001.5 (token)."""

# ruff: noqa: E501
from __future__ import annotations

import json
from datetime import timedelta

import pytest
from acceptance_support import (
    LINE,
    NOW,
    STORE,
    SYSTEM,
    UNIT_PERMISSIONS,
    WORKER,
    claim_doc,
    iso,
)

ALLOWED_VERBS = {
    "dispatch claim",
    "dispatch report-claim",
    "dispatch status",
    "dispatch pause",
    "dispatch resume",
    "dispatch answer",
    "dispatch hold",
    "needs",
    "notify",
}


def _claim(world, headers=WORKER, worker_id="castline-worker-1"):
    return world.client.post("/v1/slots/claim", json={"worker_id": worker_id}, headers=headers)


def _outcome(world, claim_id="issue-12.1-5f2a9c1e", headers=None, **over):
    body = {
        "schema": 1,
        "claim_id": claim_id,
        "outcome": "ready-to-land",
        "admission_value": world.admission_value("issue-12"),
        "head": "abc123",
        "cost_usd": 1.5,
        **over,
    }
    h = headers if headers is not None else world.claim_headers("issue-12")
    return body, world.client.post(f"/v1/claims/{claim_id}/outcome", json=body, headers=h)


# ----- AC-001.3


def test_claim_200_returns_claim_document_unchanged(world):  # AC-001.3
    doc = claim_doc(
        12,
        branch="feature/x",
        commit="deadbeef",
        issue={"title": "t", "body": "b"},
        future_field=[1, 2],
    )
    world.dispatcher.next_claims = [doc]
    r = _claim(world)
    assert r.status_code == 200
    assert r.json() == doc
    assert r.headers["content-type"].startswith("application/json")


def test_claim_asks_dispatcher_for_180_minute_lease_and_admission_step(world):  # AC-001.3 AC-001.4
    world.dispatcher.next_claims = [claim_doc(12)]
    _claim(world)
    (args,) = world.dispatcher.calls_of("dispatch claim")
    assert args[args.index("--lease") + 1] == "180"
    assert args[args.index("--admit") + 1] == "castline-admit"


def test_claim_204_carries_dispatcher_reason(world):  # AC-001.3
    world.dispatcher.null_reason = "slots full"
    r = _claim(world)
    assert r.status_code == 204
    assert r.headers["X-Castline-Reason"] == "slots full"
    assert r.content == b""


def test_claim_dispatcher_failure_is_503(world):  # AC-001.3
    world.dispatcher.claim_returncode = 1
    r = _claim(world)
    assert r.status_code == 503
    assert r.json()["detail"]["code"] == "dispatcher_failed"
    assert "premise check failed" in r.json()["detail"]["message"]


@pytest.mark.parametrize(
    "headers", [{}, {"Authorization": "Bearer wrong"}, {"Authorization": "Basic worker-secret"}]
)
def test_worker_calls_need_worker_auth(world, headers):  # AC-001.3
    r = world.client.post("/v1/slots/claim", json={"worker_id": "w"}, headers=headers)
    assert r.status_code == 401
    assert r.json()["detail"]["code"] == "worker_auth"
    assert world.dispatcher.calls == []


@pytest.mark.parametrize(
    ("returncode", "stdout", "result"),
    [
        (0, "reported\n", "reported"),
        (0, "already reported: issue-12.1\n", "already reported"),
        (3, "", "stale"),
    ],
)
def test_outcome_runs_report_command_with_outcome_unchanged(
    world, returncode, stdout, result
):  # AC-001.3
    world.dispatcher.build(12)
    world.dispatcher.report_results = [(returncode, stdout, "")]
    body, r = _outcome(world, extra_field={"nested": [1, 2]})
    assert r.status_code == 200
    assert r.json() == {"result": result}
    assert world.dispatcher.reported == [body]


def test_outcome_refused_is_409_and_books_nothing(world):  # AC-001.3
    world.dispatcher.build(12)
    world.dispatcher.report_results = [(1, "", "ERROR: head abc123 is not on the unit's branch\n")]
    _, r = _outcome(world)
    assert r.status_code == 409
    assert r.json()["detail"]["code"] == "outcome_refused"
    assert "head abc123 is not on the unit's branch" in r.json()["detail"]["message"]


def test_outcome_with_unknown_values_is_422_and_runs_nothing(world):  # AC-001.3
    world.dispatcher.build(12)
    _, r = _outcome(world, outcome="exploded")
    assert r.status_code == 422
    assert world.dispatcher.calls_of("dispatch report-claim") == []


def test_control_runs_only_dispatcher_verbs_never_a_scheduler(world):  # AC-001.3 AC-001.4
    world.dispatcher.next_claims = [claim_doc(12)]
    _claim(world)
    world.dispatcher.report_results = [(0, "reported\n", "")]
    _outcome(world)
    world.client.post(
        "/v1/claims/issue-12.1-5f2a9c1e/token",
        json={"worker_id": "w"},
        headers=world.claim_headers(),
    )
    world.client.get("/v1/status", headers={"Authorization": "Bearer admin-token"})
    assert world.dispatcher.verbs()
    assert set(world.dispatcher.verbs()) <= ALLOWED_VERBS
    assert "dispatch start" not in world.dispatcher.verbs()


# ----- AC-001.4


def test_lost_lease_is_not_handed_to_a_token_call_and_second_loss_shows_as_stuck(world):  # AC-001.4
    """Lease expiry belongs to the dispatcher; control only shows its answer and keeps no lease state."""
    world.dispatcher.build(12, minutes_left=-1)  # the lease ran out
    r = world.client.post(
        "/v1/claims/issue-12.1-5f2a9c1e/token",
        json={"worker_id": "w"},
        headers=world.claim_headers(),
    )
    assert r.status_code == 403
    assert r.json()["detail"]["code"] == "claim_not_held"
    world.dispatcher.remote.clear()
    world.dispatcher.need("stuck", "slot lost twice", 12)
    needs = world.client.get("/v1/status", headers={"Authorization": "Bearer admin-token"}).json()[
        "needs"
    ]
    assert [(n["kind"], n["reason"], n["item_id"]) for n in needs] == [
        ("stuck", "slot lost twice", f"{LINE}#12")
    ]
    assert needs[0]["waits_for_answer"] is False


def test_restart_loses_no_started_unit(build_world):  # AC-001.4
    """A restarted control (new app, same key and dispatcher state) still serves the open claim."""
    first = build_world()
    first.dispatcher.next_claims = [claim_doc(12)]
    assert _claim(first).status_code == 200
    second = build_world()
    from fastapi.testclient import TestClient

    from castline_control.main import create_app

    # new process: nothing carried over but the key, GitHub and the dispatcher's own state
    app = create_app(
        second.settings,
        runner=first.dispatcher,
        http=second.http,
        clock=second.clock,
        background=False,
    )
    client = TestClient(app)
    r = client.post(
        "/v1/claims/issue-12.1-5f2a9c1e/token",
        json={"worker_id": "w"},
        headers=first.claim_headers(),
    )
    assert r.status_code == 201, r.text
    first.dispatcher.report_results = [(0, "reported\n", "")]
    body = {
        "schema": 1,
        "claim_id": "issue-12.1-5f2a9c1e",
        "outcome": "done",
        "admission_value": first.admission_value(),
    }
    r = client.post(
        "/v1/claims/issue-12.1-5f2a9c1e/outcome", json=body, headers=first.claim_headers()
    )
    assert r.status_code == 200
    assert len(first.dispatcher.calls_of("dispatch report-claim")) == 1


def test_only_control_holds_run_store_credential(world):  # AC-001.4
    world.dispatcher.next_claims = [claim_doc(12)]
    _claim(world)
    env = world.dispatcher.envs[0]
    assert env is not None
    assert env["CPLAT_RUNS_REPO"] == STORE
    assert env.get("GH_TOKEN")
    # nothing of it reaches the worker
    assert STORE not in _claim(world).text
    r = world.client.post(
        "/v1/claims/issue-12.1-5f2a9c1e/token",
        json={"worker_id": "w"},
        headers=world.claim_headers(),
    )
    assert STORE not in json.dumps(r.json())


# ----- AC-001.5


def _token(world, headers=None, claim_id="issue-12.1-5f2a9c1e"):
    h = headers if headers is not None else world.claim_headers("issue-12")
    return world.client.post(f"/v1/claims/{claim_id}/token", json={"worker_id": "w1"}, headers=h)


def test_token_201_for_exactly_the_units_repo(world):  # AC-001.5
    world.dispatcher.build(12)
    r = _token(world)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["token"] == "ghs_unit_token_value"
    assert body["repos"] == [LINE]
    assert body["permissions"] == UNIT_PERMISSIONS
    assert body["expires_at"] == iso(NOW + timedelta(hours=1))
    (asked,) = world.gh.token_requests
    assert asked["repositories"] == [LINE.split("/")[1]]
    assert asked["permissions"] == UNIT_PERMISSIONS
    assert "workflows" not in asked["permissions"]
    assert "administration" not in asked["permissions"]
    assert STORE.split("/")[1] not in asked["repositories"]


@pytest.mark.parametrize(
    "which", ["no_header", "wrong_value", "other_item_value", "unknown_claim", "closed"]
)
def test_token_refused_403_changes_nothing(world, which):  # AC-001.5
    world.dispatcher.build(12)
    headers = world.claim_headers("issue-12")
    claim_id = "issue-12.1-5f2a9c1e"
    if which == "no_header":
        headers = dict(WORKER)
    elif which == "wrong_value":
        headers["X-Castline-Admission-Value"] = "0" * 64
    elif which == "other_item_value":
        headers = world.claim_headers("issue-99")
    elif which == "unknown_claim":
        claim_id = "issue-77.1-aaaaaaaa"
    elif which == "closed":
        world.dispatcher.remote.clear()
    r = _token(world, headers, claim_id)
    assert r.status_code == 403
    assert r.json()["detail"]["code"] == "claim_not_held"
    assert world.gh.token_requests == []


def test_token_needs_worker_auth_first(world):  # AC-001.5
    world.dispatcher.build(12)
    r = world.client.post("/v1/claims/issue-12.1-5f2a9c1e/token", json={"worker_id": "w"})
    assert r.status_code == 401
    assert r.json()["detail"]["code"] == "worker_auth"


@pytest.mark.parametrize("forbidden", [STORE, SYSTEM])
def test_token_never_for_run_store_or_system_repo(world, forbidden):  # AC-001.5
    doc = world.dispatcher.build(12)
    world.dispatcher.remote[0]["repo"] = forbidden
    from castline_control import keys

    value = keys.admission_value(world.keys(), forbidden, "issue-12")
    r = _token(world, {**WORKER, "X-Castline-Admission-Value": value})
    assert r.status_code >= 400
    assert world.gh.token_requests == []
    assert doc["claim_id"]


def test_token_github_down_is_503_and_mints_nothing(world):  # AC-001.5
    world.dispatcher.build(12)
    world.gh.down = True
    r = _token(world)
    assert r.status_code == 503
    assert r.json()["detail"]["code"] == "github_unavailable"


@pytest.mark.parametrize(
    "which", ["no_header", "wrong_value", "other_item_value", "body_value_differs", "path_differs"]
)
def test_outcome_refused_403_for_claim_not_held_and_changes_nothing(world, which):  # AC-001.5
    world.dispatcher.build(12)
    headers = world.claim_headers("issue-12")
    claim_id = "issue-12.1-5f2a9c1e"
    over = {}
    if which == "no_header":
        headers = dict(WORKER)
    elif which == "wrong_value":
        headers["X-Castline-Admission-Value"] = "f" * 64
    elif which == "other_item_value":
        headers = world.claim_headers("issue-99")
        over = {"admission_value": headers["X-Castline-Admission-Value"]}
    elif which == "body_value_differs":
        over = {"admission_value": "e" * 64}
    elif which == "path_differs":
        claim_id = "issue-13.1-5f2a9c1e"
        over = {"claim_id": "issue-12.1-5f2a9c1e"}
    body = {
        "schema": 1,
        "claim_id": over.pop("claim_id", claim_id),
        "outcome": "done",
        "admission_value": world.admission_value("issue-12"),
        **over,
    }
    r = world.client.post(f"/v1/claims/{claim_id}/outcome", json=body, headers=headers)
    assert r.status_code == 403
    assert r.json()["detail"]["code"] == "claim_not_held"
    assert world.dispatcher.calls_of("dispatch report-claim") == []


def test_claim_not_held_answers_are_identical_so_nothing_is_learned(world):  # AC-001.5
    world.dispatcher.build(12)
    unknown = _outcome(
        world, claim_id="not-a-claim", headers={**WORKER, "X-Castline-Admission-Value": "1" * 64}
    )[1]
    held = _outcome(world, headers={**WORKER, "X-Castline-Admission-Value": "1" * 64})[1]
    assert unknown.status_code == held.status_code == 403
    assert unknown.json()["detail"]["code"] == held.json()["detail"]["code"] == "claim_not_held"
