"""Unit tests of the worker router on a bare FastAPI app (no main.py wiring)."""

from __future__ import annotations

import json
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
import structlog
import structlog.testing
from fastapi import FastAPI
from fastapi.testclient import TestClient

from castline_control import admission
from castline_control import keys as keys_module
from castline_control.api.worker import worker_router
from castline_control.budget_policy import POLICY_REASON
from castline_control.claim_desk import ClaimDesk
from castline_control.cplat import ClaimResult, CplatError, ReportResult
from castline_control.errors import install_handlers
from castline_control.github_app import GitHubUnavailable, UnitToken
from castline_control.landing import CheckWait
from castline_control.settings import Settings
from castline_control.slot_labels import SlotLabels
from castline_control.worker_reports import WorkerReports

NOW = datetime(2026, 12, 25, 10, 0, tzinfo=UTC)
LINE = "o/line"
STORE = "o/store"
SYSTEM = "o/system"
CLAIM = "issue-12.1-5f2a9c1e"
AUTH = {"Authorization": "Bearer secret"}


class FakeCplat:
    def __init__(self) -> None:
        self.claim_result: ClaimResult | CplatError = ClaimResult("{}", {"claim": None})
        self.report_result: ReportResult | CplatError = ReportResult("reported")
        self.status_doc: dict[str, Any] = {}
        self.status_error: CplatError | None = None
        self.reported: list[bytes] = []

    def claim(self) -> ClaimResult:
        if isinstance(self.claim_result, CplatError):
            raise self.claim_result
        return self.claim_result

    def report(self, path: Path) -> ReportResult:
        self.reported.append(path.read_bytes())
        if isinstance(self.report_result, CplatError):
            raise self.report_result
        return self.report_result

    def status(self) -> dict[str, Any]:
        if self.status_error:
            raise self.status_error
        return self.status_doc


class FakeGitHub:
    def __init__(self) -> None:
        self.down = False
        self.repos: list[str] = []

    def unit_token(self, repo: str) -> UnitToken:
        if self.down:
            raise GitHubUnavailable("down")
        self.repos.append(repo)
        return UnitToken("tok", "2026-12-25T11:00:00Z", (repo,), {"contents": "write"})


class Env:
    def __init__(self, tmp_path: Path) -> None:
        self.settings = Settings(
            castline_repos=LINE,
            castline_system_repo=SYSTEM,
            cplat_runs_repo=STORE,
            castline_worker_auth="secret",
            castline_state_dir=tmp_path,
        )
        self.cplat = FakeCplat()
        self.github = FakeGitHub()
        self.labels = SlotLabels()
        self.keys = keys_module.derive("pem")
        app = FastAPI()
        install_handlers(app)
        app.state.settings = self.settings
        app.state.cplat = self.cplat
        app.state.claims = ClaimDesk(self.cplat.claim, lambda: NOW, wait=0.5)
        app.state.github = self.github
        app.state.reports = WorkerReports(self.settings.workers)
        app.state.slot_labels = self.labels
        app.state.check_wait = CheckWait()
        app.state.keys = self.keys
        app.state.clock = lambda: NOW
        app.include_router(worker_router())
        self.client = TestClient(app)

    def value(self, item: str = "issue-12", repo: str = LINE) -> str:
        return keys_module.admission_value(self.keys, repo, item)

    def headers(self, item: str = "issue-12", repo: str = LINE) -> dict[str, str]:
        return {**AUTH, "X-Castline-Admission-Value": self.value(item, repo)}

    def building(self, repo: str = LINE, minutes: int = 60) -> None:
        self.cplat.status_doc = {
            "repo": repo,
            "slots": {
                "remote": [
                    {
                        "claim_id": CLAIM,
                        "phase": "building",
                        "repo": repo,
                        "lease_expires_at": (NOW + timedelta(minutes=minutes)).isoformat(),
                    }
                ]
            },
        }


@pytest.fixture
def env(tmp_path: Path) -> Env:
    return Env(tmp_path)


def _body(env: Env, **over: Any) -> dict[str, Any]:
    return {
        "schema": 1,
        "claim_id": CLAIM,
        "outcome": "done",
        "admission_value": env.value(),
        **over,
    }


@pytest.mark.parametrize(
    "headers", [{}, {"Authorization": "Bearer nope"}, {"Authorization": "Basic secret"}]
)
def test_every_call_needs_the_worker_bearer(env: Env, headers: dict[str, str]) -> None:
    for method, path in (
        ("post", "/v1/slots/claim"),
        ("post", f"/v1/claims/{CLAIM}/outcome"),
        ("post", f"/v1/claims/{CLAIM}/token"),
        ("post", "/v1/workers/w/checks"),
    ):
        r = getattr(env.client, method)(path, json={}, headers=headers)
        assert r.status_code == 401
        assert r.json()["detail"]["code"] == "worker_auth"


def test_claim_200_passes_bytes_and_records_label(env: Env) -> None:
    raw = '{"claim_id":  "issue-12.1-5f2a9c1e", "z": 1}\n'
    env.cplat.claim_result = ClaimResult(raw, json.loads(raw))
    r = env.client.post("/v1/slots/claim", json={"worker_id": "w1"}, headers=AUTH)
    assert r.status_code == 200
    assert r.content == raw.encode()
    assert env.labels.get(CLAIM) == "w1"


def test_claim_204_reason_is_one_ascii_line(env: Env) -> None:
    env.cplat.claim_result = ClaimResult(
        '{"claim": null}', {"claim": None, "reason": "slots\nfull \u00e9"}
    )
    r = env.client.post("/v1/slots/claim", json={"worker_id": "w"}, headers=AUTH)
    assert r.status_code == 204
    assert r.headers["X-Castline-Reason"] == "slots full ?"
    assert r.content == b""


def test_claim_failure_503(env: Env) -> None:
    env.cplat.claim_result = CplatError("premise check failed", 1)
    r = env.client.post("/v1/slots/claim", json={"worker_id": "w"}, headers=AUTH)
    assert r.status_code == 503
    assert r.json()["detail"] == {"code": "dispatcher_failed", "message": "premise check failed"}


class _Gate:
    def __init__(self, answer: str | CplatError | None) -> None:
        self.answer = answer

    def check(self) -> str | None:
        if isinstance(self.answer, CplatError):
            raise self.answer
        return self.answer


def _with_gate(env: Env, answer: str | CplatError | None) -> list[int]:
    env.client.app.state.policy_gate = _Gate(answer)  # type: ignore[attr-defined]
    calls: list[int] = []
    real = env.cplat.claim

    def counted() -> ClaimResult:
        calls.append(1)
        return real()

    env.client.app.state.claims = ClaimDesk(counted, lambda: NOW, wait=0.5)  # type: ignore[attr-defined]
    return calls


def test_claim_policy_mismatch_204_runs_no_claim_command(env: Env) -> None:
    calls = _with_gate(env, POLICY_REASON)
    r = env.client.post("/v1/slots/claim", json={"worker_id": "w"}, headers=AUTH)
    assert r.status_code == 204
    assert r.headers["X-Castline-Reason"] == POLICY_REASON
    assert calls == []


def test_claim_policy_status_failure_503_runs_no_claim_command(env: Env) -> None:
    calls = _with_gate(env, CplatError("status failed", 1))
    r = env.client.post("/v1/slots/claim", json={"worker_id": "w"}, headers=AUTH)
    assert r.status_code == 503
    assert r.json()["detail"] == {"code": "dispatcher_failed", "message": "status failed"}
    assert calls == []


def test_claim_with_agreeing_policy_passes_the_dispatchers_reason(env: Env) -> None:
    calls = _with_gate(env, None)
    env.cplat.claim_result = ClaimResult('{"claim": null}', {"claim": None, "reason": "budget"})
    r = env.client.post("/v1/slots/claim", json={"worker_id": "w"}, headers=AUTH)
    assert r.status_code == 204
    assert r.headers["X-Castline-Reason"] == "budget"
    assert calls == [1]


def test_a_503_logs_its_reason_and_a_refusal_does_not(env: Env) -> None:
    env.cplat.claim_result = CplatError("the claim command did not finish within 600 s")
    with structlog.testing.capture_logs() as logs:
        env.client.post("/v1/slots/claim", json={"worker_id": "w"}, headers=AUTH)
        env.client.post("/v1/slots/claim", json={"worker_id": "w"})
    failed = [e for e in logs if e["event"] == "request_failed"]
    assert failed == [
        {
            "event": "request_failed",
            "log_level": "warning",
            "path": "/v1/slots/claim",
            "code": "dispatcher_failed",
            "reason": "the claim command did not finish within 600 s",
        }
    ]


def test_a_claim_that_outlasts_its_worker_goes_to_the_next_one(env: Env) -> None:
    raw = '{"claim_id": "issue-12.1-5f2a9c1e"}'
    go = threading.Event()
    calls: list[int] = []

    def slow() -> ClaimResult:
        calls.append(1)
        go.wait(10)
        return ClaimResult(raw, json.loads(raw))

    env.client.app.state.claims = ClaimDesk(slow, lambda: NOW, wait=0.1)  # type: ignore[attr-defined]
    r = env.client.post("/v1/slots/claim", json={"worker_id": "w1"}, headers=AUTH)
    assert r.status_code == 503
    assert r.json()["detail"]["code"] == "dispatcher_busy"
    go.set()
    env.client.app.state.claims._wait = 10  # type: ignore[attr-defined]
    r = env.client.post("/v1/slots/claim", json={"worker_id": "w2"}, headers=AUTH)
    assert (r.status_code, r.content) == (200, raw.encode())
    assert env.labels.get(CLAIM) == "w2"
    assert calls == [1]


def test_claim_worker_id_validated(env: Env) -> None:
    assert (
        env.client.post("/v1/slots/claim", json={"worker_id": "x" * 254}, headers=AUTH).status_code
        == 422
    )
    assert env.client.post("/v1/slots/claim", json={}, headers=AUTH).status_code == 422


def test_outcome_passes_raw_body_and_maps_results(env: Env) -> None:
    body = _body(env, extra={"n": [1]})
    for outcome, status, code in (
        ("reported", 200, None),
        ("already reported", 200, None),
        ("stale", 200, None),
        ("not_held", 403, "claim_not_held"),
        ("refused", 409, "outcome_refused"),
        ("running", 503, "dispatcher_busy"),
    ):
        env.cplat.report_result = ReportResult(outcome, "msg")
        r = env.client.post(f"/v1/claims/{CLAIM}/outcome", json=body, headers=env.headers())
        assert r.status_code == status
        if code:
            assert r.json()["detail"]["code"] == code
        else:
            assert r.json() == {"result": outcome}
    assert all(json.loads(raw) == body for raw in env.cplat.reported)
    assert len(list(env.settings.outcomes.glob(f"{CLAIM}.*.json"))) == 6


def test_a_finished_change_of_a_held_item_waits_for_the_owner(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[tuple[str, int]] = []

    def landing_hold(repo: str, number: int, *_: Any) -> str | None:
        asked.append((repo, number))
        return reason

    monkeypatch.setattr(admission, "landing_hold", landing_hold)
    body = _body(env, outcome="ready-to-land", pull_request="https://x/pull/3", escalation=None)
    url = f"/v1/claims/{CLAIM}/outcome"
    reason: str | None = None
    assert env.client.post(url, json=body, headers=env.headers()).status_code == 200
    assert json.loads(env.cplat.reported[-1]) == body  # not held: unchanged
    reason = "issue edited after triage"
    assert env.client.post(url, json=body, headers=env.headers()).status_code == 200
    sent = json.loads(env.cplat.reported[-1])
    assert asked == [(LINE, 12), (LINE, 12)]
    assert sent["outcome"] == "escalated"
    assert sent["escalation"]["cause"] == "decision"
    assert sent["escalation"]["reason"].startswith("issue edited after triage: https://x/pull/3")
    assert len(sent["escalation"]["reason"]) <= 300  # the dispatcher shows no more
    assert {**sent, "outcome": 0, "escalation": 0} == {**body, "outcome": 0, "escalation": 0}


def test_an_edit_made_while_the_checks_run_stops_the_merge(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    steps: list[str] = []
    running = True

    def must_wait(_self: CheckWait, claim_id: str, repo: str, change: str, *_: Any) -> bool:
        assert (claim_id, repo, change) == (CLAIM, LINE, "https://x/pull/3")
        steps.append("checks")
        return running

    def landing_hold(*_: Any) -> str | None:
        steps.append("issue")
        return "issue edited after triage"

    monkeypatch.setattr(CheckWait, "must_wait", must_wait)
    monkeypatch.setattr(admission, "landing_hold", landing_hold)
    body = _body(env, outcome="ready-to-land", pull_request="https://x/pull/3", escalation=None)
    url = f"/v1/claims/{CLAIM}/outcome"
    r = env.client.post(url, json=body, headers=env.headers())
    assert (r.status_code, r.json()["detail"]["code"]) == (503, "checks_running")
    assert env.cplat.reported == []
    running = False
    assert env.client.post(url, json=body, headers=env.headers()).status_code == 200
    assert steps == ["checks", "checks", "issue"]  # the look at the issue comes last
    assert json.loads(env.cplat.reported[-1])["outcome"] == "escalated"


def test_a_worker_that_asks_again_has_lost_its_unit(env: Env) -> None:
    env.labels.set(CLAIM, "w1")
    env.client.post("/v1/slots/claim", json={"worker_id": "w2"}, headers=AUTH)
    assert env.labels.dropped(CLAIM) is False
    env.client.post("/v1/slots/claim", json={"worker_id": "w1"}, headers=AUTH)
    assert env.labels.dropped(CLAIM) is True


@pytest.mark.parametrize(
    ("error", "code"),
    [(GitHubUnavailable("down"), "github_unavailable"), (CplatError("x"), "dispatcher_failed")],
)
def test_a_landing_that_cannot_be_checked_is_not_reported(
    env: Env, monkeypatch: pytest.MonkeyPatch, error: Exception, code: str
) -> None:
    def landing_hold(*_: Any) -> str | None:
        raise error

    monkeypatch.setattr(admission, "landing_hold", landing_hold)
    body = _body(env, outcome="ready-to-land")
    r = env.client.post(f"/v1/claims/{CLAIM}/outcome", json=body, headers=env.headers())
    assert (r.status_code, r.json()["detail"]["code"]) == (503, code)
    assert env.cplat.reported == []


def test_outcome_report_failure_503(env: Env) -> None:
    env.cplat.report_result = CplatError("boom", 2)
    r = env.client.post(f"/v1/claims/{CLAIM}/outcome", json=_body(env), headers=env.headers())
    assert r.status_code == 503
    assert r.json()["detail"]["code"] == "dispatcher_failed"


@pytest.mark.parametrize(
    "which", ["no_header", "wrong", "other_item", "body_value", "path", "bad_id"]
)
def test_outcome_403_runs_nothing(env: Env, which: str) -> None:
    headers = env.headers()
    claim_id = CLAIM
    over: dict[str, Any] = {}
    if which == "no_header":
        headers = dict(AUTH)
    elif which == "wrong":
        headers["X-Castline-Admission-Value"] = "0" * 64
        over = {"admission_value": "0" * 64}
        headers["X-Castline-Admission-Value"] = "1" * 64
    elif which == "other_item":
        headers = env.headers("issue-99")
        over = {"admission_value": headers["X-Castline-Admission-Value"]}
    elif which == "body_value":
        over = {"admission_value": "e" * 64}
    elif which == "path":
        claim_id = "issue-13.1-5f2a9c1e"
    elif which == "bad_id":
        claim_id = "nonsense"
        over = {"claim_id": claim_id}
    r = env.client.post(f"/v1/claims/{claim_id}/outcome", json=_body(env, **over), headers=headers)
    assert r.status_code == 403
    assert r.json()["detail"] == {
        "code": "claim_not_held",
        "message": f"this slot does not hold claim {claim_id}",
    }
    assert env.cplat.reported == []


def test_outcome_validation_422_first(env: Env) -> None:
    r = env.client.post(
        f"/v1/claims/{CLAIM}/outcome", json=_body(env, outcome="exploded"), headers=AUTH
    )
    assert r.status_code == 422


def _token(env: Env, headers: dict[str, str] | None = None) -> Any:
    return env.client.post(
        f"/v1/claims/{CLAIM}/token",
        json={"worker_id": "w"},
        headers=env.headers() if headers is None else headers,
    )


def test_token_201_for_the_units_repo(env: Env) -> None:
    env.building()
    r = _token(env)
    assert r.status_code == 201
    assert r.json() == {
        "token": "tok",
        "expires_at": "2026-12-25T11:00:00Z",
        "repos": [LINE],
        "permissions": {"contents": "write"},
    }
    assert env.github.repos == [LINE]


@pytest.mark.parametrize(
    "which", ["no_header", "wrong", "other_item", "unknown", "expired", "landing"]
)
def test_token_403(env: Env, which: str) -> None:
    env.building(minutes=-1 if which == "expired" else 60)
    headers = env.headers()
    if which == "no_header":
        headers = dict(AUTH)
    elif which == "wrong":
        headers["X-Castline-Admission-Value"] = "0" * 64
    elif which == "other_item":
        headers = env.headers("issue-99")
    elif which == "unknown":
        env.cplat.status_doc["slots"]["remote"] = []
    elif which == "landing":
        env.cplat.status_doc["slots"]["remote"][0]["phase"] = "landing"
    r = _token(env, headers)
    assert r.status_code == 403
    assert r.json()["detail"]["code"] == "claim_not_held"
    assert env.github.repos == []


@pytest.mark.parametrize("repo", [STORE, SYSTEM])
def test_token_never_for_store_or_system(env: Env, repo: str) -> None:
    env.building(repo=repo)
    r = _token(env, env.headers(repo=repo))
    assert r.status_code == 500
    assert env.github.repos == []


def test_token_github_down_503(env: Env) -> None:
    env.building()
    env.github.down = True
    r = _token(env)
    assert r.status_code == 503
    assert r.json()["detail"]["code"] == "github_unavailable"


def test_token_status_failure_503(env: Env) -> None:
    env.cplat.status_error = CplatError("no status", 1)
    r = _token(env)
    assert r.status_code == 503
    assert r.json()["detail"]["code"] == "dispatcher_failed"


def _checks(**over: Any) -> dict[str, Any]:
    return {
        "sdlc_foundry_version": "v6.0.0",
        "checks": [{"name": "host", "status": "ok", "fix": None}],
        "claude_credential_expires_at": None,
        **over,
    }


def test_checks_stored_204(env: Env) -> None:
    r = env.client.post("/v1/workers/w1/checks", json=_checks(), headers=AUTH)
    assert r.status_code == 204
    (report,) = WorkerReports(env.settings.workers).all()
    assert report.worker_id == "w1"
    assert report.received_at == "2026-12-25T10:00:00Z"
    assert report.body["sdlc_foundry_version"] == "v6.0.0"


@pytest.mark.parametrize(
    "body",
    [
        _checks(checks=[{"name": "a", "status": "maybe", "fix": None}]),
        _checks(checks=[{"name": "a", "status": "fail", "fix": "x" * 201}]),
        {"checks": []},
    ],
)
def test_checks_validation_422(env: Env, body: dict[str, Any]) -> None:
    assert env.client.post("/v1/workers/w1/checks", json=body, headers=AUTH).status_code == 422


def test_checks_worker_id_too_long_422(env: Env) -> None:
    r = env.client.post(f"/v1/workers/{'x' * 254}/checks", json=_checks(), headers=AUTH)
    assert r.status_code == 422
