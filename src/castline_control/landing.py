"""Keeps a finished change with its worker until the checks of its pull request have ended.

The dispatcher waits for those checks itself and then merges without a look at the issue, so an edit
made meanwhile would not stop the merge. Control therefore takes the outcome only once the checks
have ended, and looks at the issue right before it hands the change to the dispatcher.
"""

from __future__ import annotations

import re
import threading
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from castline_control.cplat import Cplat
from castline_control.github_app import GitHubApp, GitHubUnavailable

WAIT_MAX = timedelta(minutes=30)  # then the dispatcher waits, as it can also update the branch
NO_CHECKS_AFTER = timedelta(minutes=2)  # a repo without CI: no check appears
LEASE_RESERVE = timedelta(minutes=10)  # the outcome must arrive before the claim's lease ends


@dataclass(frozen=True)
class _Wait:
    since: datetime
    until: datetime


def _lease(status: dict[str, Any], claim_id: str) -> datetime | None:
    remote = (status.get("slots") or {}).get("remote") or []
    for row in remote:
        if isinstance(row, dict) and row.get("claim_id") == claim_id:
            try:
                lease = datetime.fromisoformat(str(row.get("lease_expires_at")))
            except ValueError:
                return None
            return lease.replace(tzinfo=UTC) if lease.tzinfo is None else lease
    return None


def checks_running(repo: str, pull_request: str, gh: GitHubApp) -> bool | None:
    """Whether a check of the open pull request still runs; None when it has no check at all."""
    found = re.search(r"/pull/(\d+)$", pull_request)
    if not found:
        return False
    token = gh.control_token()
    path = f"/repos/{repo}/pulls/{found.group(1)}"
    response = gh.api("GET", path, token=token)
    if response.status_code == 404:
        return False
    if response.status_code != 200:
        raise GitHubUnavailable(f"GitHub answered {response.status_code} for GET {path}")
    pull = response.json()
    if pull.get("state") != "open":
        return False
    commit = f"/repos/{repo}/commits/{pull['head']['sha']}"
    runs = gh.get_all(f"{commit}/check-runs", token=token, key="check_runs")
    response = gh.api("GET", f"{commit}/status", token=token)
    if response.status_code != 200:
        raise GitHubUnavailable(f"GitHub answered {response.status_code} for GET {commit}/status")
    combined = response.json()
    statuses = int(combined.get("total_count") or 0)
    if not runs and not statuses:
        return None
    return any(r.get("status") != "completed" for r in runs) or (
        statuses > 0 and combined.get("state") == "pending"
    )


class CheckWait:
    """Until when each finished change may wait for its checks (in memory: a restarted control
    starts the wait again, never past the lease)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._waits: dict[str, _Wait] = {}

    def _wait(self, claim_id: str, cplat: Cplat, now: datetime) -> _Wait | None:
        with self._lock:
            known = self._waits.get(claim_id)
        if known is not None:
            return known
        lease = _lease(cplat.status(), claim_id)
        if lease is None:  # not building any more: the dispatcher knows what to answer
            return None
        wait = _Wait(now, min(now + WAIT_MAX, lease - LEASE_RESERVE))
        with self._lock:
            self._waits = {k: w for k, w in self._waits.items() if w.until > now}
            self._waits[claim_id] = wait
        return wait

    def must_wait(
        self,
        claim_id: str,
        repo: str,
        pull_request: str,
        gh: GitHubApp,
        cplat: Cplat,
        now: datetime,
    ) -> bool:
        """True while the worker should keep the finished change and ask again."""
        wait = self._wait(claim_id, cplat, now)
        if wait is None or now >= wait.until:
            return False
        running = checks_running(repo, pull_request, gh)
        if running is None:
            return now - wait.since < NO_CHECKS_AFTER
        return running
