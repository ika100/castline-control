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
    printed = []
    original = world.dispatcher.run

    def spy(*args, **kwargs):
        result = original(*args, **kwargs)
        if "claim" in [str(a) for a in args[0]]:  # the claim command, not the gate's status call
            printed.append(result)
        return result

    world.dispatcher.run = spy
    r = _claim(world)
    assert r.status_code == 200
    (claim_result,) = printed
    # the bytes the dispatcher printed, not a re-serialization of them
    assert r.content == claim_result.stdout.encode()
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
    world.client.post("/v1/line/pause", headers={"Authorization": "Bearer admin-token"})
    world.client.post("/v1/line/resume", headers={"Authorization": "Bearer admin-token"})
    verbs = world.dispatcher.verbs()
    assert verbs
    # every subprocess is a recognised dispatcher verb: an unrecognised or non-cplat call
    # (verbs() skips it) would make the lengths differ
    assert len(verbs) == len(world.dispatcher.calls), world.dispatcher.calls
    assert set(verbs) <= ALLOWED_VERBS
    for scheduling in ("start", "run", "loop", "tick", "cycle", "schedule", "next", "pick"):
        assert f"dispatch {scheduling}" not in verbs


# ----- AC-001.4


def test_expired_lease_is_not_handed_a_token(world):  # AC-001.4
    """Only the real behaviour: a claim whose lease ran out gets no token, and none is minted."""
    world.dispatcher.build(12, minutes_left=-1)  # the lease ran out
    r = world.client.post(
        "/v1/claims/issue-12.1-5f2a9c1e/token",
        json={"worker_id": "w"},
        headers=world.claim_headers(),
    )
    assert r.status_code == 403
    assert r.json()["detail"]["code"] == "claim_not_held"
    assert world.gh.token_requests == []


def test_restart_loses_no_started_unit(build_world):  # AC-001.4
    """A restarted control keeps only a display label: admissions are recomputed from the key, state is the dispatcher's."""
    from acceptance_support import OWNER
    from fastapi.testclient import TestClient

    from castline_control.main import create_app

    first = build_world()
    first.dispatcher.next_claims = [claim_doc(12)]
    assert _claim(first, worker_id="castline-worker-1").status_code == 200
    value_before = first.admission_value()

    # new process: a fresh app with fresh dispatcher state object (the open claim is in the
    # dispatcher's own persistent state), fresh GitHub double, nothing of control's memory
    second = build_world()
    second.dispatcher.build(12)
    app = create_app(
        second.settings,
        runner=second.dispatcher,
        http=second.http,
        clock=second.clock,
        background=False,
    )
    client = TestClient(app)
    assert second.admission_value() == value_before  # recomputed from the key alone
    assert second.dispatcher.calls == []  # nothing was loaded or replayed at start
    headers = first.claim_headers()
    r = client.post(
        "/v1/claims/issue-12.1-5f2a9c1e/token", json={"worker_id": "w"}, headers=headers
    )
    assert r.status_code == 201, r.text
    # a value that is not the recomputed one is still refused on the new app
    bad = {**headers, "X-Castline-Admission-Value": "0" * 64}
    r = client.post("/v1/claims/issue-12.1-5f2a9c1e/token", json={"worker_id": "w"}, headers=bad)
    assert r.status_code == 403
    second.dispatcher.report_results = [(0, "reported\n", "")]
    body = {
        "schema": 1,
        "claim_id": "issue-12.1-5f2a9c1e",
        "outcome": "done",
        "admission_value": value_before,
    }
    r = client.post("/v1/claims/issue-12.1-5f2a9c1e/outcome", json=body, headers=headers)
    assert r.status_code == 200
    assert len(second.dispatcher.calls_of("dispatch report-claim")) == 1
    # the claim-to-worker display label is kept in a file, so status can tell a lost worker
    status = client.get("/v1/status", headers=OWNER).json()
    (building,) = [s for s in status["slots"] if s["state"] == "building"]
    assert building["claim_id"] == "issue-12.1-5f2a9c1e"
    assert building["worker_id"] == "castline-worker-1"


def test_only_control_holds_run_store_credential(world):  # AC-001.4
    world.dispatcher.next_claims = [claim_doc(12)]
    first = _claim(world)
    assert first.status_code == 200
    env = world.dispatcher.envs[0]
    assert env is not None
    assert env["CPLAT_RUNS_REPO"] == STORE
    assert env.get("GH_TOKEN")
    # nothing of it reaches the worker: not in the first claim's body or headers ...
    assert STORE not in first.text
    assert STORE.split("/")[1] not in first.text
    assert all(STORE not in v for v in first.headers.values())
    # ... nor in the token request control makes or the token answer the worker gets
    r = world.client.post(
        "/v1/claims/issue-12.1-5f2a9c1e/token",
        json={"worker_id": "w"},
        headers=world.claim_headers(),
    )
    assert r.status_code == 201, r.text
    (asked,) = world.gh.token_requests
    assert asked["repositories"] == [LINE.split("/")[1]]
    assert STORE not in json.dumps(asked)
    assert STORE.split("/")[1] not in asked["repositories"]
    answer = r.json()
    assert STORE not in json.dumps(answer)
    assert answer["repos"] == [LINE]
    assert STORE.split("/")[1] not in json.dumps(answer["repos"])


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
    assert r.status_code == 500  # the design's guard: a configuration error, never a token
    assert world.gh.token_requests == []
    assert not [p for p in world.gh_paths() if p.endswith("/access_tokens")]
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


@pytest.mark.parametrize(
    ("returncode", "stderr"),
    [
        (1, "ERROR: unknown claim issue-12.1-5f2a9c1e\n"),
        (1, "ERROR: admission value of issue-12.1-5f2a9c1e does not match\n"),
    ],
)
def test_outcome_report_command_refusing_the_claim_is_403_claim_not_held(
    world, returncode, stderr
):  # AC-001.5
    # the claim is no longer open (or its value no longer matches) in the dispatcher's records
    world.dispatcher.report_results = [(returncode, "", stderr)]
    _, r = _outcome(world)
    assert r.status_code == 403
    detail = r.json()["detail"]
    assert detail["code"] == "claim_not_held"
    assert detail["message"] == "this slot does not hold claim issue-12.1-5f2a9c1e"
    assert "unknown claim" not in detail["message"]


def test_claim_not_held_answers_are_identical_so_nothing_is_learned(world):  # AC-001.5
    world.dispatcher.build(12)
    claim_id = "issue-12.1-5f2a9c1e"
    wrong = {**WORKER, "X-Castline-Admission-Value": "1" * 64}
    answers = [
        _outcome(world, headers=dict(WORKER))[1],  # no header
        _outcome(world, headers=wrong)[1],  # wrong value
        _outcome(world, admission_value="e" * 64)[1],  # body value differs
    ]
    world.dispatcher.report_results = [(1, "", "ERROR: unknown claim issue-12.1-5f2a9c1e\n")]
    answers.append(_outcome(world)[1])  # the dispatcher no longer knows the claim
    bodies = [a.json() for a in answers]
    assert all(a.status_code == 403 for a in answers)
    # one answer for every cause: same status, code and text, nothing to tell them apart
    assert bodies[1:] == bodies[:-1]
    assert bodies[0] == {
        "detail": {
            "code": "claim_not_held",
            "message": f"this slot does not hold claim {claim_id}",
        }
    }
    # a claim id that is no claim at all answers with the same text, naming that id
    unknown = _outcome(world, claim_id="not-a-claim", headers=wrong)[1]
    assert unknown.status_code == 403
    assert unknown.json() == {
        "detail": {
            "code": "claim_not_held",
            "message": "this slot does not hold claim not-a-claim",
        }
    }
