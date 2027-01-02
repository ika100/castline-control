"""Support of the acceptance tests of spec 002: a fake dispatcher that shows `plan`, `held` and `starts`
like the pinned `cplat dispatch status --json`, and the two installs (subscription, API key).

Nothing here imports castline_control at module level.
"""

# ruff: noqa: E501
from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from acceptance_support import OWNER, WORKER, FakeDispatcher

POLICY_REASON = "budget policy does not match the install: run castline check"
FIRST_READING = "plan usage unknown (waiting for the first reading)"
NEW_READING = "plan usage unknown (waiting for the new reading)"

SUB_ENV = {"CASTLINE_CLAUDE_AUTH": "subscription"}
API_ENV = {
    "CASTLINE_CLAUDE_AUTH": "api-key",
    "CASTLINE_DAILY_BUDGET_USD": "20",
    "ANTHROPIC_API_KEY": "sk-ant-test",
}
# the variables a test world must not inherit from the developer's shell
SUB_DROP = ("CASTLINE_DAILY_BUDGET_USD", "ANTHROPIC_API_KEY")
API_DROP = ("CLAUDE_CODE_OAUTH_TOKEN",)


def plan_doc(
    *,
    five_used: float | None = 30.0,
    week_used: float | None = 41.0,
    pace: float | None = 46.0,
    source: str = "reading",
    read_at: str | None = "2026-12-24T11:56:00+00:00",
    hold: str | None = None,
    limit_until: str | None = None,
    first_reading: bool = False,
    new_reading: bool = False,
    five_resets: str | None = "2026-12-24T15:45:00+00:00",
    week_resets: str | None = "2026-12-28T00:00:00+00:00",
) -> dict[str, Any]:
    """The `plan` object of `cplat dispatch status --json` (docs/JSON-OUTPUTS.md)."""
    return {
        "source": source,
        "read_at": read_at,
        "five_hour": {"used": five_used, "resets_at": five_resets, "stop": 80.0},
        "seven_day": {"used": week_used, "resets_at": week_resets, "pace": pace, "target": 92.0},
        "filler": False,
        "hold": hold,
        "max_running": None,
        "limit_until": limit_until,
        "origin": "statusline",
        "first_reading": first_reading,
        "new_reading": new_reading,
    }


class PlanDispatcher(FakeDispatcher):
    """The fake dispatcher with the fields of a line repo in mode `plan` (default) or `cost`."""

    def __init__(self, plan: dict[str, Any] | None = None, limit_usd: float | None = None) -> None:
        super().__init__()
        self.plan: dict[str, Any] | None = plan if plan is not None else plan_doc()
        self.limit_usd = limit_usd
        self.month_limit_usd: float | None = None
        self.token_limit: int | None = None
        self.held: list[dict[str, Any]] = []

    @classmethod
    def cost_mode(cls, limit_usd: float | None = 20.0) -> PlanDispatcher:
        """A line repo in mode `cost`: `plan` is null and the daily limit is set."""
        disp = cls(limit_usd=limit_usd)
        disp.plan = None
        return disp

    def _status(self) -> dict[str, Any]:
        doc = super()._status()
        doc["cost"] = {
            **doc["cost"],
            "day": "2026-12-24",
            "month_used_usd": 0.0,
            "month_limit_usd": self.month_limit_usd,
        }
        doc["tokens"] = {
            **doc["tokens"],
            "day": "2026-12-24",
            "used": 0,
            "limit": self.token_limit,
            "raised": False,
        }
        doc["plan"] = self.plan
        doc["held"] = self.held
        hold = (self.plan or {}).get("hold")
        if self.paused:
            why, text = "paused", "paused"
        elif hold:
            why, text = "plan window", hold
        else:
            why, text = None, None
        doc["starts"] = {"allowed": why is None, "why_not": why, "text": text}
        return doc


def sub_world(
    build_world: Callable[..., Any],
    dispatcher: PlanDispatcher | None = None,
    *,
    env: dict[str, str] | None = None,
    drop: tuple[str, ...] = (),
    **kw: Any,
) -> Any:
    """A world of a subscription install (no daily budget setting)."""
    env = {**SUB_ENV, **(env or {})}
    return build_world(
        env=env,
        drop=(*(k for k in SUB_DROP if k not in env), *drop),
        runner=dispatcher or PlanDispatcher(),
        **kw,
    )


def api_world(
    build_world: Callable[..., Any],
    dispatcher: FakeDispatcher | None = None,
    *,
    env: dict[str, str] | None = None,
    drop: tuple[str, ...] = (),
    **kw: Any,
) -> Any:
    """A world of an API-key install with a daily budget of 20 USD."""
    env = {**API_ENV, **(env or {})}
    return build_world(
        env=env,
        drop=(*(k for k in API_DROP if k not in env), *drop),
        runner=dispatcher or PlanDispatcher.cost_mode(20.0),
        **kw,
    )


class Strict(dict[str, Any]):
    """A document whose missing key is a failed assertion (missing behaviour), not a KeyError."""

    def __missing__(self, key: str) -> Any:
        raise AssertionError(f"the document has no {key!r}; it has {sorted(self)}")


def status(world: Any) -> dict[str, Any]:
    r = world.client.get("/v1/status", headers=OWNER)
    assert r.status_code == 200, r.text
    return Strict(r.json())


def holds(world: Any) -> dict[str, str | None]:
    """`start_holds` of the status as {reason: until}."""
    return {h["reason"]: h["until"] for h in status(world)["start_holds"]}


def build_or_fail(build_world: Callable[..., Any], **kw: Any) -> Any:
    """Build a world; a setting that control rejects at start is a failed assertion, not a test error."""
    try:
        return build_world(**kw)
    except ValueError as exc:  # pydantic's ValidationError
        raise AssertionError(f"control does not start with this setting: {exc}") from exc


def claim_call(world: Any, worker_id: str = "castline-worker-1") -> Any:
    return world.client.post("/v1/slots/claim", json={"worker_id": worker_id}, headers=WORKER)


def report_checks(world: Any, worker_id: str = "w1") -> None:
    body = {
        "sdlc_foundry_version": "6.3.0",
        "checks": [{"name": "allowlisted host", "status": "ok", "fix": None}],
        "claude_credential_expires_at": "2027-06-01T00:00:00Z",
    }
    r = world.client.post(f"/v1/workers/{worker_id}/checks", json=body, headers=WORKER)
    assert r.status_code == 204, r.text


def checks(world: Any) -> dict[str, dict[str, Any]]:
    r = world.client.get("/v1/check", headers=OWNER)
    assert r.status_code == 200, r.text
    doc = r.json()
    return Strict({c["name"]: c for c in doc["checks"]})


def check_doc(world: Any) -> dict[str, Any]:
    r = world.client.get("/v1/check", headers=OWNER)
    assert r.status_code == 200, r.text
    doc: dict[str, Any] = r.json()
    return doc


def dockerfile_ref(root: Path) -> str:
    for line in (root / "Dockerfile").read_text().splitlines():
        if line.startswith("ARG SDLC_FOUNDRY_REF="):
            return line.split("=", 1)[1].strip()
    raise AssertionError("the Dockerfile has no ARG SDLC_FOUNDRY_REF")
