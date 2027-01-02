"""The line repo's budget policy against the install: the dispatcher's `status` is compared with
`CASTLINE_CLAUDE_AUTH` and `CASTLINE_DAILY_BUDGET_USD`. Control keeps no budget state."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from typing import Any

import structlog

from castline_control.settings import Settings

log = structlog.get_logger()

POLICY_REASON = "budget policy does not match the install: run castline check"
MAX_AGE_SECONDS = 60.0
_TOLERANCE = 0.005


def _section(status: dict[str, Any], name: str) -> dict[str, Any]:
    value = status.get(name)
    return value if isinstance(value, dict) else {}


def _num(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value)


def mismatch(status: dict[str, Any], auth_mode: str | None, daily_usd: float | None) -> str | None:
    """The problem text when the policy disagrees with the install, else None."""
    if auth_mode is None:
        return "the Claude auth mode is not set"
    plan = status.get("plan")
    cost = _section(status, "cost")
    if auth_mode == "subscription":
        if not isinstance(plan, dict):
            return "the line repo's budget is not mode plan"
        tokens = _section(status, "tokens")
        if (
            cost.get("limit_usd") is not None
            or cost.get("month_limit_usd") is not None
            or tokens.get("limit") is not None
        ):
            return "the line repo's budget sets a daily, monthly or token cap"
        return None
    if plan is not None:
        return "the line repo's budget is mode plan"
    if daily_usd is None:
        return "CASTLINE_DAILY_BUDGET_USD is not set"
    limit = _num(cost.get("limit_usd"))
    if limit is None or abs(limit - daily_usd) > _TOLERANCE:
        shown = "unset" if limit is None else f"{limit:g}"
        return f"the line repo's usd_per_day {shown} is not the installed {daily_usd:g}"
    return None


def fix(auth_mode: str | None, daily_usd: float | None, line_repo: str) -> str:
    """The check's one-line fix for a disagreement."""
    if auth_mode == "subscription":
        return (
            "set budget to {mode: plan} without usd_per_day, usd_per_month and tokens_per_day "
            f"in .platform/dispatch.yml of {line_repo}"
        )
    if auth_mode == "api-key":
        installed = "<daily budget>" if daily_usd is None else f"{daily_usd:g}"
        return (
            f"set budget to {{mode: cost, usd_per_day: {installed}}} in .platform/dispatch.yml "
            f"of {line_repo}, or re-run the install with its value"
        )
    return (
        "set CASTLINE_CLAUDE_AUTH to subscription or api-key first; "
        "the budget policy is compared with it"
    )


class PolicyGate:
    """Tells a claim whether the policy agrees; reuses one status for at most 60 seconds."""

    def __init__(
        self,
        status: Callable[[], dict[str, Any]],
        settings: Settings,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self._status = status
        self._settings = settings
        self._monotonic = monotonic
        self._lock = threading.Lock()
        self._read_at: float | None = None
        self._cached: dict[str, Any] = {}

    def check(self) -> str | None:
        """POLICY_REASON or None; raises CplatError when the status cannot be read."""
        with self._lock:
            now = self._monotonic()
            if self._read_at is None or now - self._read_at >= MAX_AGE_SECONDS:
                self._read_at = None
                self._cached = self._status()
                self._read_at = now
            status = self._cached
        problem = mismatch(status, self._settings.auth_mode, self._settings.daily_budget_usd)
        if problem is None:
            return None
        log.warning("policy_mismatch", problem=problem)
        return POLICY_REASON
