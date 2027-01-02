"""A finished change stays with its worker until the checks of its pull request have ended."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest

from castline_control.github_app import GitHubUnavailable
from castline_control.landing import LEASE_RESERVE, NO_CHECKS_AFTER, WAIT_MAX, CheckWait

NOW = datetime(2027, 1, 2, 10, 0, tzinfo=UTC)
CLAIM = "issue-12.1-5f2a9c1e"
PR = "https://github.com/o/r/pull/3"


class FakeCplat:
    def __init__(self, lease: str | None) -> None:
        self.lease = lease
        self.asked = 0

    def status(self) -> dict[str, Any]:
        self.asked += 1
        rows = [{"claim_id": CLAIM, "lease_expires_at": self.lease}] if self.lease else []
        return {"slots": {"remote": [{"claim_id": "other"}, *rows]}}


class FakeGitHub:
    def __init__(self, runs: list[str], status: tuple[str, int] = ("pending", 0)) -> None:
        self.runs = runs
        self.status = status
        self.state = "open"
        self.code = 200
        self.paths: list[str] = []

    def control_token(self) -> str:
        return "t"

    def api(self, method: str, path: str, *, token: str) -> httpx.Response:
        self.paths.append(path)
        if path == "/repos/o/r/pulls/3":
            return httpx.Response(self.code, json={"state": self.state, "head": {"sha": "abc"}})
        assert path == "/repos/o/r/commits/abc/status"
        return httpx.Response(200, json={"state": self.status[0], "total_count": self.status[1]})

    def get_all(self, path: str, *, token: str, key: str) -> list[dict[str, str]]:
        assert (path, key) == ("/repos/o/r/commits/abc/check-runs", "check_runs")
        return [{"status": s} for s in self.runs]


def _ask(
    wait: CheckWait,
    gh: FakeGitHub,
    cplat: FakeCplat | None = None,
    *,
    after: timedelta = timedelta(0),
    pull_request: str = PR,
) -> bool:
    cplat = cplat or FakeCplat((NOW + timedelta(hours=2)).isoformat())
    return wait.must_wait(CLAIM, "o/r", pull_request, gh, cplat, NOW + after)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("runs", "status", "waits"),
    [
        (["completed", "in_progress"], ("pending", 0), True),
        (["queued"], ("success", 1), True),
        (["completed"], ("pending", 0), False),  # no commit status at all reads as pending
        (["completed"], ("pending", 1), True),
        ([], ("success", 1), False),
        (["completed"], ("failure", 2), False),  # red: the dispatcher reports it
    ],
)
def test_waits_while_a_check_runs(runs: list[str], status: tuple[str, int], waits: bool) -> None:
    assert _ask(CheckWait(), FakeGitHub(runs, status)) is waits


def test_a_repo_without_checks_waits_only_shortly() -> None:
    wait, gh = CheckWait(), FakeGitHub([])
    assert _ask(wait, gh) is True
    assert _ask(wait, gh, after=NO_CHECKS_AFTER) is False


def test_the_wait_ends_and_the_lease_is_read_once() -> None:
    wait, gh = CheckWait(), FakeGitHub(["queued"])
    cplat = FakeCplat((NOW + timedelta(hours=2)).isoformat())
    assert _ask(wait, gh, cplat, after=timedelta(0)) is True
    assert _ask(wait, gh, cplat, after=WAIT_MAX - timedelta(seconds=1)) is True
    assert _ask(wait, gh, cplat, after=WAIT_MAX) is False
    assert cplat.asked == 1


def test_the_wait_never_reaches_the_end_of_the_lease() -> None:
    wait, gh = CheckWait(), FakeGitHub(["queued"])
    cplat = FakeCplat((NOW + LEASE_RESERVE + timedelta(minutes=5)).isoformat())
    assert _ask(wait, gh, cplat) is True
    assert _ask(wait, gh, cplat, after=timedelta(minutes=5)) is False


@pytest.mark.parametrize("lease", [None, "soon"])
def test_no_wait_without_a_lease(lease: str | None) -> None:
    gh = FakeGitHub(["queued"])
    assert _ask(CheckWait(), gh, FakeCplat(lease)) is False
    assert gh.paths == []


def test_no_wait_without_an_open_pull_request() -> None:
    gh = FakeGitHub(["queued"])
    assert _ask(CheckWait(), gh, pull_request="the change") is False
    gh.state = "closed"
    assert _ask(CheckWait(), gh) is False
    gh.state, gh.code = "open", 404
    assert _ask(CheckWait(), gh) is False
    gh.code = 403
    with pytest.raises(GitHubUnavailable):
        _ask(CheckWait(), gh)
