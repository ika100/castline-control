"""The status document of `GET /v1/status`, derived per request from the dispatcher's output."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

from castline_control import budget_policy, items
from castline_control.settings import Settings
from castline_control.slot_labels import SlotLabels
from castline_control.worker_reports import MAX_AGE, Report

WINDOW = timedelta(days=14)
NEED_KINDS = ("hold", "escalation", "stuck", "answer", "budget")


def parse_time(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed.astimezone(UTC)


def utc_z(value: Any) -> str | None:
    """RFC 3339 UTC with a `Z`; an unparsable text is passed on as it is."""
    if value is None:
        return None
    parsed = parse_time(value)
    return parsed.strftime("%Y-%m-%dT%H:%M:%SZ") if parsed else str(value)


def line_state(status: Mapping[str, Any]) -> str:
    """`running`, `paused` (a remote unit still builds) or `paused, drained`."""
    if status.get("paused") is None:
        return "running"
    remote = (status.get("slots") or {}).get("remote") or []
    if any(r.get("phase") == "building" for r in remote):
        return "paused"
    return "paused, drained"


def _worker_lost(
    claim: Mapping[str, Any], labels: SlotLabels | None, reporting: set[str], now: datetime
) -> bool:
    """True when nobody builds the unit any more, although its claim lasts until the lease ends:
    its worker asked for other work, or sent no report for longer than a running one does."""
    claim_id = str(claim.get("claim_id"))
    worker = labels.get(claim_id) if labels else None
    if labels is None or worker is None:
        return False
    since = parse_time(claim.get("claimed_at"))
    silent = worker not in reporting and since is not None and now - since > MAX_AGE
    return labels.dropped(claim_id) or silent


def _slots(
    status: Mapping[str, Any],
    labels: SlotLabels | None,
    line_repo: str,
    reporting: set[str],
    now: datetime,
) -> list[dict[str, Any]]:
    slots = status.get("slots") or {}
    remote = [r for r in slots.get("remote") or [] if r.get("phase") == "building"]
    rows: list[dict[str, Any]] = []
    for n in range(1, int(slots.get("total") or 0) + 1):
        claim = next((r for r in remote if r.get("slot") == n), None)
        if claim is None:
            rows.append(
                {
                    "worker_id": None,
                    "state": "idle",
                    "claim_id": None,
                    "item_id": None,
                    "since": None,
                    "lease_expires_at": None,
                    "worker_lost": False,
                }
            )
            continue
        item = items.of_slot(claim, status, line_repo)
        claim_id = str(claim.get("claim_id"))
        rows.append(
            {
                "worker_id": labels.get(claim_id) if labels else None,
                "state": "building",
                "claim_id": claim_id,
                "item_id": items.format_item(item) if item else None,
                "since": utc_z(claim.get("claimed_at")),
                "lease_expires_at": utc_z(claim.get("lease_expires_at")),
                "worker_lost": _worker_lost(claim, labels, reporting, now),
            }
        )
    return rows


def _current(rows: list[dict[str, Any]], status: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Without the escalations that are over: the dispatcher lists every stop of an item, also the
    answered ones, so only the newest counts, and none while the item is being built again."""
    newest: dict[str, dict[str, Any]] = {}
    for row in rows:
        if row["kind"] == "escalation" and row["item_id"]:
            last = newest.get(row["item_id"])
            if last is None or str(row["since"] or "") >= str(last["since"] or ""):
                newest[row["item_id"]] = row

    def keep(row: dict[str, Any]) -> bool:
        if row["kind"] != "escalation" or not row["item_id"]:
            return True
        item = items.parse(row["item_id"])
        return newest[row["item_id"]] is row and not (item and items.building(item, status))

    return [row for row in rows if keep(row)]


def _answerable_hold(
    item: items.Item, need: Mapping[str, Any], needs: Mapping[str, Any], status: Mapping[str, Any]
) -> bool:
    """A hold that `answer` releases: control's own, with no question beside it, not building."""
    return (
        need.get("kind") == "hold"
        and items.held_by_edit(item, needs)
        and not items.waits_for_answer(item, needs)
        and not items.building(item, status)
    )


def _needs(
    needs: Mapping[str, Any], status: Mapping[str, Any], line_repo: str | None
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for need in items.need_items(needs):
        kind = need.get("kind")
        if kind not in NEED_KINDS:
            continue
        obj = need.get("object") or {}
        if kind != "budget" and obj.get("repo") != line_repo:
            continue
        item = items.from_object(obj) if kind != "budget" else None
        rows.append(
            {
                "item_id": items.format_item(item) if item else None,
                "kind": kind,
                "reason": str(need.get("reason") or ""),
                "since": utc_z(need.get("since")),
                "waits_for_answer": kind in items.WAITING_KINDS
                or (item is not None and _answerable_hold(item, need, needs, status)),
            }
        )
    return _current(rows, status)


def _budget(
    status: Mapping[str, Any], needs: Sequence[dict[str, Any]], now: datetime
) -> dict[str, Any]:
    cost = status.get("cost") or {}
    daily = float(cost.get("limit_usd") or 0)
    used = float(cost.get("used_usd") or 0)
    unknown = bool((status.get("tokens") or {}).get("unknown"))
    midnight = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return {
        "daily_usd": daily,
        "used_usd": used,
        "usage_unknown": unknown,
        "resets_at": midnight.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "reached": any(n["kind"] == "budget" for n in needs) or used >= daily > 0,
    }


def _obj(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _plan_usage(status: Mapping[str, Any], now: datetime) -> dict[str, Any] | None:
    plan = status.get("plan")
    if not isinstance(plan, Mapping):
        return None
    source = plan.get("source")
    read_at = parse_time(plan.get("read_at"))
    age = max(0, int((now - read_at).total_seconds() // 60)) if read_at else None
    five, week = _obj(plan.get("five_hour")), _obj(plan.get("seven_day"))
    return {
        "source": "usage-limit message" if source == "limit" else source,
        "read_at": utc_z(plan.get("read_at")),
        "age_minutes": age,
        "five_hour": {
            "used_percent": five.get("used"),
            "stop_percent": five.get("stop"),
            "resets_at": utc_z(five.get("resets_at")),
        },
        "week": {
            "used_percent": week.get("used"),
            "pace_percent": week.get("pace"),
            "target_percent": week.get("target"),
            "resets_at": utc_z(week.get("resets_at")),
        },
    }


def _plan_hold_until(plan: Mapping[str, Any]) -> str | None:
    if plan.get("limit_until"):
        return utc_z(plan.get("limit_until"))
    five, week = _obj(plan.get("five_hour")), _obj(plan.get("seven_day"))
    used, stop = five.get("used"), five.get("stop")
    if isinstance(used, int | float) and isinstance(stop, int | float) and used >= stop:
        return utc_z(five.get("resets_at"))
    return utc_z(week.get("resets_at"))


def _start_holds(
    status: Mapping[str, Any],
    need_rows: Sequence[Mapping[str, Any]],
    settings: Settings,
    now: datetime,
) -> list[dict[str, Any]]:
    holds: list[dict[str, Any]] = []

    def add(reason: str, until: str | None) -> None:
        if all(h["reason"] != reason for h in holds):
            holds.append({"reason": reason, "until": until})

    plan = _obj(status.get("plan"))
    plan_hold = plan.get("hold")
    budget_need = any(n["kind"] == "budget" for n in need_rows)
    if status.get("paused") is not None:
        add("paused", None)
    if budget_need:
        midnight = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
        add("budget", midnight.strftime("%Y-%m-%dT%H:%M:%SZ"))
    if plan_hold is not None:
        add(str(plan_hold), _plan_hold_until(plan))
    if plan.get("first_reading") is True:
        add("plan usage unknown (waiting for the first reading)", None)
    starts_text = _obj(status.get("starts")).get("text")
    for entry in status.get("held") or []:
        if not isinstance(entry, Mapping) or entry.get("reason") != "budget":
            continue
        detail = str(entry.get("detail") or "")
        if detail == plan_hold or (budget_need and detail == starts_text):
            continue
        add(detail, None)
    if budget_policy.mismatch(dict(status), settings.auth_mode, settings.daily_budget_usd):
        add(budget_policy.POLICY_REASON, None)
    return holds


def _credential(name: str, expires: Any, now: datetime) -> dict[str, Any] | None:
    parsed = parse_time(expires)
    if parsed is not None and parsed - now > WINDOW:
        return None
    return {
        "name": name,
        "expires_at": utc_z(expires) if parsed is not None else None,
        "expiry_unknown": parsed is None,
    }


def _credentials(
    reports: Sequence[Report], settings: Settings, now: datetime
) -> list[dict[str, Any]]:
    wanted = [
        ("claude credential (control)", settings.castline_claude_expires_at),
        *(
            (
                f"claude credential ({r.worker_id})",
                r.body.get("claude_credential_expires_at"),
            )
            for r in reports
        ),
    ]
    found = (_credential(name, expires, now) for name, expires in wanted)
    return [c for c in found if c is not None]


def build(
    status: Mapping[str, Any],
    needs: Mapping[str, Any],
    reports: Sequence[Report],
    settings: Settings,
    clock: Callable[[], datetime],
    labels: SlotLabels | None = None,
) -> dict[str, Any]:
    now = clock().astimezone(UTC)
    need_rows = _needs(needs, status, settings.castline_line_repo)
    return {
        "schema": 2,
        "auth_mode": settings.auth_mode,
        "line_state": line_state(status),
        "slots": _slots(
            status, labels, settings.castline_line_repo or "", {r.worker_id for r in reports}, now
        ),
        "needs": need_rows,
        "budget": _budget(status, need_rows, now) if settings.auth_mode == "api-key" else None,
        "plan_usage": _plan_usage(status, now) if settings.auth_mode == "subscription" else None,
        "start_holds": _start_holds(status, need_rows, settings, now),
        "credentials": _credentials(reports, settings, now),
    }
