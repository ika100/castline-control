"""Hands out work: one claim command at a time, and no reserved item is lost.

`cplat dispatch claim` reserves an item before it prints the claim. A command that is stopped in
between leaves the item reserved for its whole lease with no worker building it. So a claim is never
stopped because its caller stopped waiting: it runs on, and the next worker to ask gets its result.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime

import structlog

from castline_control.cplat import ClaimResult, CplatError

WAIT_SECONDS = 55.0  # the worker gives up after 60 s

log = structlog.get_logger()


class ClaimBusyError(Exception):
    """A claim command is still running at the caller's deadline."""


class _Attempt:
    """One claim command; `waiting` is False once its caller has given up."""

    def __init__(self) -> None:
        self.done = threading.Event()
        self.waiting = True
        self.result: ClaimResult | None = None
        self.error: Exception | None = None


class ClaimDesk:
    def __init__(
        self,
        claim: Callable[[], ClaimResult],
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        wait: float = WAIT_SECONDS,
    ) -> None:
        self._claim = claim
        self._clock = clock
        self._wait = wait
        self._turn = threading.Lock()  # held while a claim command runs; its thread releases it
        self._state = threading.Lock()  # guards `_spare` and `_Attempt.waiting`
        self._spare: ClaimResult | None = None

    def claim(self) -> ClaimResult:
        """The next claim; `ClaimBusyError` at the deadline, `CplatError` when it failed."""
        deadline = time.monotonic() + self._wait
        if not self._turn.acquire(timeout=self._wait):
            raise ClaimBusyError
        spare = self._take_spare()
        if spare is not None:
            self._turn.release()
            return spare
        attempt = _Attempt()
        try:
            threading.Thread(target=self._run, args=(attempt,), name="claim", daemon=True).start()
        except BaseException:
            self._turn.release()
            raise
        attempt.done.wait(max(deadline - time.monotonic(), 0.0))
        with self._state:
            if not attempt.done.is_set():
                attempt.waiting = False
                raise ClaimBusyError
        if attempt.error is not None:
            raise attempt.error
        if attempt.result is None:  # pragma: no cover - _run sets one of the two
            raise CplatError("the claim command gave no result")
        return attempt.result

    def _run(self, attempt: _Attempt) -> None:
        try:
            try:
                attempt.result = self._claim()
            except Exception as exc:
                attempt.error = exc
            with self._state:
                attempt.done.set()
                if attempt.waiting:
                    return
                if attempt.result is not None and attempt.result.claim_id:
                    self._spare = attempt.result
            if attempt.error is not None:
                log.warning("late_claim_failed", reason=str(attempt.error))
            elif attempt.result is not None and attempt.result.claim_id:
                log.info("late_claim_kept", claim_id=attempt.result.claim_id)
        finally:
            self._turn.release()

    def _take_spare(self) -> ClaimResult | None:
        """The kept claim, unless its lease ran out: the dispatcher then offers the item again."""
        with self._state:
            spare, self._spare = self._spare, None
        if spare is None:
            return None
        try:
            lease = datetime.fromisoformat(str(spare.document.get("lease_expires_at")))
        except ValueError:
            return spare
        if lease.tzinfo is None:
            lease = lease.replace(tzinfo=UTC)
        return spare if lease > self._clock() else None
