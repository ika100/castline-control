"""ClaimDesk: one claim at a time, late results kept for the next caller."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

import pytest

from castline_control.claim_desk import ClaimBusyError, ClaimDesk
from castline_control.cplat import ClaimResult, CplatError

NOW = datetime(2026, 12, 30, 21, 0, tzinfo=UTC)
LATER = "2026-12-31T00:00:00+00:00"


def result(claim_id: str, lease: str | None = LATER) -> ClaimResult:
    return ClaimResult(claim_id, {"claim_id": claim_id, "lease_expires_at": lease})


NOTHING = ClaimResult("{}", {"claim": None, "reason": "no ready item"})


class Slow:
    """The first claim waits for `go`; the following ones return at once."""

    def __init__(self, first: ClaimResult | Exception, *more: ClaimResult) -> None:
        self.go = threading.Event()
        self.first = first
        self.more = list(more)
        self.calls = 0

    def __call__(self) -> ClaimResult:
        self.calls += 1
        if self.calls > 1:
            return self.more.pop(0)
        self.go.wait(10)
        if isinstance(self.first, Exception):
            raise self.first
        return self.first


def late(claim: Slow) -> ClaimDesk:
    """A desk whose first caller gave up and whose first command then ended."""
    desk = ClaimDesk(claim, lambda: NOW, wait=0.05)
    with pytest.raises(ClaimBusyError):
        desk.claim()
    claim.go.set()
    desk._wait = 10
    return desk


def test_result_and_error_reach_the_caller():
    assert ClaimDesk(lambda: NOTHING).claim() is NOTHING

    def fail() -> ClaimResult:
        raise CplatError("premise check failed", 1)

    desk = ClaimDesk(fail)
    for _ in range(2):  # a failure frees the turn
        with pytest.raises(CplatError, match="premise check failed"):
            desk.claim()


@pytest.mark.parametrize("lease", [LATER, "2026-12-31T00:00:00", None])
def test_a_late_claim_goes_to_the_next_caller_once(lease):
    claim = Slow(result("a", lease), result("b"))
    desk = late(claim)
    assert desk.claim().claim_id == "a"
    assert claim.calls == 1
    assert desk.claim().claim_id == "b"


@pytest.mark.parametrize(
    "first", [NOTHING, CplatError("boom"), result("a", "2026-12-30T20:59:59+00:00")]
)
def test_a_late_result_without_a_live_claim_is_dropped(first):
    claim = Slow(first, result("b"))
    assert late(claim).claim().claim_id == "b"


def test_a_second_caller_is_busy_while_a_claim_runs():
    claim = Slow(result("a"))
    desk = ClaimDesk(claim, lambda: NOW, wait=0.05)
    for _ in range(3):
        with pytest.raises(ClaimBusyError):
            desk.claim()
    assert claim.calls == 1
    claim.go.set()


def test_claims_never_overlap():
    running, most = 0, 0
    lock = threading.Lock()

    def count() -> ClaimResult:
        nonlocal running, most
        with lock:
            running += 1
            most = max(most, running)
        time.sleep(0.02)
        with lock:
            running -= 1
        return NOTHING

    call: Callable[[], ClaimResult] = ClaimDesk(count).claim
    with ThreadPoolExecutor(6) as pool:
        assert all(f.result() is NOTHING for f in [pool.submit(call) for _ in range(6)])
    assert most == 1
