"""The ticker: keeps the clones current, expires leases, sweeps edited issues, notifies.

Control never claims, reports or starts a dispatch here: the dispatcher's own verbs do that.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from typing import Any

import structlog

from castline_control import admission
from castline_control.cplat import Cplat
from castline_control.github_app import GitHubApp
from castline_control.keys import Keys
from castline_control.repo_sync import RepoSync
from castline_control.settings import Settings

JOIN_TIMEOUT = 5.0
RELEASE_EVERY = 10  # ticks; `cplat needs` costs GitHub calls, a hold left over harms nothing

log = structlog.get_logger()


class Ticker:
    def __init__(
        self,
        sync: RepoSync,
        cplat: Cplat,
        gh: GitHubApp,
        keys: Keys,
        settings: Settings,
        period: float,
    ) -> None:
        self._sync = sync
        self._cplat = cplat
        self._gh = gh
        self._keys = keys
        self._settings = settings
        self._period = period
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._ticks = 0

    def _step(self, name: str, action: Callable[[], Any]) -> None:
        try:
            result = action()
        except Exception as exc:  # a failing step must not stop the others
            log.warning(
                "tick_step_failed", step=name, error=str(exc), error_type=type(exc).__name__
            )
            return
        if name in ("freeze_sweep", "release_closed") and result:
            log.info("tick_step_ok", step=name, issues=result)
        else:
            log.debug("tick_step_ok", step=name)

    def tick(self) -> None:
        """One pass: clone sync, lease expiry (via status), freeze sweep, notifier pass; every
        tenth pass also clears the holds of closed issues."""
        self._ticks += 1
        self._step("clone_sync", self._sync.refresh)
        # `dispatch status` expires the leases that ran out
        self._step("lease_expiry", self._cplat.status)
        repo = self._settings.castline_line_repo
        if repo:
            self._step(
                "freeze_sweep",
                lambda: admission.sweep(repo, self._gh, self._cplat, self._keys),
            )
            if self._ticks % RELEASE_EVERY == 0:
                self._step(
                    "release_closed",
                    lambda: admission.release_closed(repo, self._gh, self._cplat),
                )
        else:
            log.warning("tick_step_skipped", step="freeze_sweep", reason="no line repo")
        try:
            system = self._sync.system_clone
        except Exception as exc:
            log.warning("tick_step_failed", step="notify", error=str(exc))
            return
        if system is not None:
            self._step("notify", lambda: self._cplat.notify_once(system))

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self.tick()
            except Exception as exc:  # the loop itself never dies
                log.error("tick_failed", error=str(exc))
            self._stop.wait(self._period)

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="ticker", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        thread = self._thread
        if thread is not None:
            thread.join(JOIN_TIMEOUT)
        self._thread = None
