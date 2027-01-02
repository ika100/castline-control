from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from castline_control import admission, freeze, keys
from castline_control.api.owner import owner_router
from castline_control.cplat import CplatError
from castline_control.errors import install_handlers
from castline_control.github_app import AdminCheck, GitHubUnavailable
from castline_control.settings import Settings
from castline_control.slot_labels import SlotLabels
from castline_control.worker_reports import WorkerReports

LINE = "o/line"
NOW = datetime(2026, 12, 24, 12, 0, tzinfo=UTC)
AUTH = {"Authorization": "Bearer admin"}
KEYS = keys.derive("pem")


class FakeCplat:
    def __init__(self, clone: Path) -> None:
        self.line_clone = clone
        self.calls: list[str] = []
        self.paused: bool = False
        self.remote: list[dict[str, Any]] = []
        self.queue: list[str] = []
        self.need_items: list[dict[str, Any]] = []
        self.fail: str | None = None
        self.answers: list[tuple[str, str]] = []
        self.delivered = True
        self.released: list[str] = []

    def _guard(self, name: str) -> None:
        self.calls.append(name)
        if self.fail == name:
            raise CplatError("boom", 1)

    def status(self) -> dict[str, Any]:
        self._guard("status")
        return {
            "paused": {"since": "x"} if self.paused else None,
            "slots": {"total": 2, "remote": self.remote},
            "queue": self.queue,
            "cost": {"limit_usd": 10, "used_usd": 1},
            "tokens": {"unknown": []},
        }

    def needs(self) -> dict[str, Any]:
        self._guard("needs")
        return {"items": self.need_items}

    def pause_drain(self) -> None:
        self._guard("pause")
        self.paused = True

    def resume(self) -> None:
        self._guard("resume")
        self.paused = False

    def answer(self, item: str, text: str) -> bool:
        self._guard("answer")
        self.answers.append((item, text))
        return self.delivered

    def release(self, item: str) -> None:
        self._guard("release")
        self.released.append(item)


class FakeGitHubApp:
    def __init__(self) -> None:
        self.issue_status = 200
        self.paths: list[str] = []
        self.comments: list[str] = []
        self.down = False

    def user_admin(self, token: str, repo: str) -> AdminCheck:
        if token == "admin":
            return AdminCheck("alice", True, True)
        return AdminCheck("bob", False, True)

    def control_token(self) -> str:
        return "ctl"

    def api(self, method: str, path: str, *, token: str | None = None, **kw: Any) -> httpx.Response:
        if self.down:
            raise GitHubUnavailable("down")
        if method == "POST":
            self.comments.append(kw["json"]["body"])
            return httpx.Response(201)
        self.paths.append(path)
        return httpx.Response(self.issue_status)


@pytest.fixture
def env(tmp_path: Path) -> tuple[TestClient, FakeCplat, FakeGitHubApp, FastAPI]:
    app = FastAPI()
    install_handlers(app)
    cplat = FakeCplat(tmp_path / "clone")
    gh = FakeGitHubApp()
    app.state.settings = Settings(
        castline_repos=LINE, castline_system_repo="o/sys", castline_claude_auth="api-key"
    )
    app.state.cplat = cplat
    app.state.github = gh
    app.state.keys = KEYS
    app.state.reports = WorkerReports(tmp_path / "workers")
    app.state.slot_labels = SlotLabels()
    app.state.clock = lambda: NOW
    app.include_router(owner_router(None))
    return TestClient(app), cplat, gh, app


def _need(kind: str, number: int | None) -> dict[str, Any]:
    obj = {"repo": LINE, "issue": number} if number else {}
    since = "2026-12-24T09:00:00Z"
    return {"kind": kind, "reason": f"{kind} reason", "since": since, "object": obj}


def _answer(client: TestClient, item: str = f"{LINE}#14", text: str = "go", headers=AUTH):
    return client.post(
        f"/v1/items/{quote(item, safe='')}/answer", json={"text": text}, headers=headers
    )


def test_every_route_is_guarded_and_runs_nothing(env: Any) -> None:
    client, cplat, _, _ = env
    cplat.need_items = [_need("escalation", 14)]
    calls = [
        client.get("/v1/status"),
        client.post("/v1/line/pause"),
        client.post("/v1/line/resume"),
        client.post(f"/v1/items/{quote(LINE + '#14', safe='')}/answer", json={"text": "x"}),
        client.post(
            f"/v1/items/{quote(LINE + '#14', safe='')}/answer",
            json={"text": ""},
            headers={"Authorization": "Bearer user"},
        ),
    ]
    assert [c.status_code for c in calls] == [401, 401, 401, 401, 403]
    assert cplat.calls == []


def test_status_document(env: Any) -> None:
    client, cplat, _, app = env
    cplat.need_items = [_need("hold", 14)]
    app.state.slot_labels.set("c1", "w1")
    cplat.remote = [
        {
            "slot": 1,
            "claim_id": "c1",
            "phase": "building",
            "repo": LINE,
            "item": "issue-3",
            "claimed_at": "2026-12-24T10:00:00Z",
            "lease_expires_at": "2026-12-24T13:00:00Z",
        }
    ]
    doc = client.get("/v1/status", headers=AUTH).json()
    assert doc["schema"] == 2
    assert doc["slots"][0]["worker_id"] == "w1"
    assert doc["slots"][0]["item_id"] == f"{LINE}#3"
    assert doc["needs"][0]["kind"] == "hold"


@pytest.mark.parametrize("failing", ["status", "needs"])
def test_status_dispatcher_failure_is_503(env: Any, failing: str) -> None:
    client, cplat, _, _ = env
    cplat.fail = failing
    r = client.get("/v1/status", headers=AUTH)
    assert r.status_code == 503
    assert r.json()["detail"] == {"code": "dispatcher_failed", "message": "boom"}


def test_pause_and_resume(env: Any) -> None:
    client, cplat, _, _ = env
    cplat.remote = [{"phase": "building"}]
    assert client.post("/v1/line/pause", headers=AUTH).json() == {"line_state": "paused"}
    cplat.remote = []
    assert client.post("/v1/line/pause", headers=AUTH).json() == {"line_state": "paused, drained"}
    assert client.post("/v1/line/resume", headers=AUTH).json() == {"line_state": "running"}
    assert cplat.calls.count("pause") == 2
    assert cplat.calls.count("resume") == 1


def test_pause_failure_is_503(env: Any) -> None:
    client, cplat, _, _ = env
    cplat.fail = "pause"
    assert client.post("/v1/line/pause", headers=AUTH).status_code == 503


def test_answer_waiting_item(env: Any) -> None:
    client, cplat, gh, _ = env
    cplat.need_items = [_need("escalation", 14)]
    r = _answer(client)
    assert r.status_code == 200
    assert r.json() == {"item_id": f"{LINE}#14", "state": "answered"}
    assert cplat.answers == [("#14", "go")]
    assert gh.paths == []  # the dispatcher knows the item: no GitHub lookup
    (comment,) = gh.comments
    assert freeze.parse_answer(KEYS, comment, repo=LINE, number=14) == freeze.Answer(
        "escalation reason", "go"
    )


def test_answer_is_kept_with_the_newest_question(env: Any) -> None:
    client, cplat, gh, _ = env
    first, second = _need("escalation", 14), _need("escalation", 14)
    cplat.need_items = [
        {**second, "reason": "second question", "since": "2026-12-24T11:00:00Z"},
        {**first, "reason": "first question"},
    ]
    assert _answer(client).status_code == 200
    answer = freeze.parse_answer(KEYS, gh.comments[0], repo=LINE, number=14)
    assert answer == freeze.Answer("second question", "go")


def test_answer_that_cannot_be_kept_is_not_delivered(env: Any) -> None:
    client, cplat, gh, _ = env
    cplat.need_items = [_need("escalation", 14)]
    gh.down = True
    r = _answer(client)
    assert (r.status_code, r.json()["detail"]["code"]) == (503, "github_unavailable")
    assert cplat.answers == []


def test_an_answered_item_that_builds_again_takes_no_second_answer(env: Any) -> None:
    client, cplat, _, _ = env
    cplat.need_items = [_need("escalation", 14)]
    cplat.remote = [{"phase": "building", "item": "#14", "slot": 1}]  # as the dispatcher prints it
    r = _answer(client)
    assert r.status_code == 409
    assert "is building" in r.json()["detail"]["message"]


@pytest.mark.parametrize(
    ("setup", "state"),
    [
        ("hold", "held: hold reason"),
        ("stuck", "stuck"),
        ("none", "not waiting"),
        ("queue", "ready"),
        ("building", "building"),
    ],
)
def test_answer_not_waiting_is_409(env: Any, setup: str, state: str) -> None:
    client, cplat, _, _ = env
    if setup in ("hold", "stuck"):
        cplat.need_items = [_need(setup, 14)]
    elif setup == "queue":
        cplat.queue = ["issue-14"]
    elif setup == "building":
        cplat.remote = [{"phase": "building", "repo": LINE, "item": "issue-14", "slot": 1}]
    r = _answer(client)
    assert r.status_code == 409
    assert r.json()["detail"] == {
        "code": "not_waiting",
        "message": f"item {LINE}#14 is {state}, it waits for no answer",
    }
    assert cplat.answers == []


@pytest.mark.parametrize("item", ["nonsense", "other/repo#1", f"{LINE}#x", f"{LINE}:spec-001"])
def test_answer_unknown_item_is_404(env: Any, item: str) -> None:
    client, cplat, _, _ = env
    r = _answer(client, item)
    assert r.status_code == 404
    assert r.json()["detail"] == {"code": "unknown_item", "message": f"unknown item {item}"}
    assert cplat.answers == []


def test_answer_issue_github_404_is_unknown(env: Any) -> None:
    client, cplat, gh, _ = env
    gh.issue_status = 404
    assert _answer(client).status_code == 404
    assert gh.paths == [f"/repos/{LINE}/issues/14"]


def test_answer_spec_with_directory(env: Any) -> None:
    client, cplat, _, _ = env
    (cplat.line_clone / "docs" / "specs" / "001-foo").mkdir(parents=True)
    cplat.queue = ["spec-001"]
    r = _answer(client, f"{LINE}:spec-001")
    assert r.status_code == 409
    assert "is ready" in r.json()["detail"]["message"]
    cplat.need_items = [
        {
            "kind": "answer",
            "reason": "q",
            "since": "s",
            "object": {"repo": LINE, "spec": "001-foo"},
        }
    ]
    assert _answer(client, f"{LINE}:spec-001").status_code == 200
    assert cplat.answers == [("spec-001", "go")]


@pytest.mark.parametrize("text", ["", "x" * 4001])
def test_answer_text_bounds_are_422(env: Any, text: str) -> None:
    client, cplat, _, _ = env
    cplat.need_items = [_need("escalation", 14)]
    assert _answer(client, text=text).status_code == 422
    assert cplat.answers == []


def test_answer_dispatcher_failure_and_busy(env: Any) -> None:
    client, cplat, _, _ = env
    cplat.need_items = [_need("escalation", 14)]
    cplat.delivered = False
    r = _answer(client)
    assert (r.status_code, r.json()["detail"]["code"]) == (503, "dispatcher_busy")
    cplat.delivered = True
    cplat.fail = "answer"
    r = _answer(client)
    assert (r.status_code, r.json()["detail"]["code"]) == (503, "dispatcher_failed")


def test_status_and_needs_run_side_by_side(env: Any) -> None:
    client, cplat, _, _ = env
    import threading

    both = threading.Barrier(2, timeout=5)
    plain_status, plain_needs = cplat.status, cplat.needs

    def status() -> dict[str, Any]:
        both.wait()  # breaks (BrokenBarrierError) unless needs runs at the same time
        return plain_status()

    def needs() -> dict[str, Any]:
        both.wait()
        return plain_needs()

    cplat.status, cplat.needs = status, needs
    r = client.get("/v1/status", headers=AUTH)
    assert r.status_code == 200
    assert sorted(cplat.calls) == ["needs", "status"]


# ----- an issue held for an edit before anybody built it


def _held(number: int = 14) -> dict[str, Any]:
    return {**_need("hold", number), "reason": admission.HOLD_REASON}


@pytest.fixture
def gone(monkeypatch: pytest.MonkeyPatch) -> dict[str, str | None]:
    """What admission finds about the frozen text: None means it is there."""
    found: dict[str, str | None] = {"reason": None}
    monkeypatch.setattr(admission, "frozen_text_gone", lambda *_: found["reason"])
    return found


def test_answer_releases_an_issue_held_for_an_edit(env: Any, gone: Any) -> None:
    client, cplat, gh, _ = env
    cplat.need_items = [_held()]
    shown = client.get("/v1/status", headers=AUTH).json()["needs"]
    assert [n["waits_for_answer"] for n in shown] == [True]
    r = _answer(client, text="Build it as it was")
    assert (r.status_code, r.json()["state"]) == (200, "answered")
    assert cplat.released == ["issue-14"]
    assert cplat.answers == []  # the dispatcher has no stop to answer
    (comment,) = gh.comments
    assert freeze.parse_answer(KEYS, comment, repo=LINE, number=14) == freeze.Answer(
        admission.HELD_QUESTION, "Build it as it was"
    )


def test_an_issue_without_its_frozen_text_is_not_released(env: Any, gone: Any) -> None:
    client, cplat, gh, _ = env
    cplat.need_items = [_held()]
    gone["reason"] = "the freeze comment of #14 is gone"
    r = _answer(client)
    assert r.status_code == 409
    assert r.json()["detail"] == {"code": "not_waiting", "message": gone["reason"]}
    assert (cplat.released, gh.comments) == ([], [])


def test_a_held_issue_with_a_question_goes_to_the_dispatcher(env: Any, gone: Any) -> None:
    client, cplat, _, _ = env
    cplat.need_items = [_held(), _need("escalation", 14)]
    shown = client.get("/v1/status", headers=AUTH).json()["needs"]
    assert {n["kind"]: n["waits_for_answer"] for n in shown} == {"hold": False, "escalation": True}
    assert _answer(client).status_code == 200
    assert (cplat.answers, cplat.released) == ([("#14", "go")], [])


def test_a_held_issue_that_is_being_built_takes_no_answer(env: Any, gone: Any) -> None:
    client, cplat, _, _ = env
    cplat.need_items = [_held()]
    cplat.remote = [{"phase": "building", "item": "#14", "slot": 1}]
    shown = client.get("/v1/status", headers=AUTH).json()["needs"]
    assert [n["waits_for_answer"] for n in shown] == [False]
    assert _answer(client).status_code == 409
    assert cplat.released == []


def test_a_hold_that_cannot_be_cleared_is_503(env: Any, gone: Any) -> None:
    client, cplat, _, _ = env
    cplat.need_items = [_held()]
    cplat.fail = "release"
    r = _answer(client)
    assert (r.status_code, r.json()["detail"]["code"]) == (503, "dispatcher_failed")
