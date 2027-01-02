"""Worker calls: claim, outcome, unit token, check reports."""

from __future__ import annotations

import json
import logging
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Path, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool

from castline_control import admission, items
from castline_control import keys as keys_module
from castline_control.budget_policy import PolicyGate
from castline_control.claim_desk import ClaimBusyError, ClaimDesk
from castline_control.cplat import Cplat, CplatError
from castline_control.errors import ApiError
from castline_control.github_app import GitHubApp, GitHubUnavailable
from castline_control.keys import Keys
from castline_control.landing import CheckWait
from castline_control.settings import Settings
from castline_control.slot_labels import SlotLabels
from castline_control.worker_auth import admission_header, not_held, require_worker
from castline_control.worker_reports import WorkerReports

log = logging.getLogger(__name__)

WorkerId = Annotated[str, Field(min_length=1, max_length=253)]


@dataclass(frozen=True)
class WorkerDeps:
    settings: Settings
    cplat: Cplat
    claims: ClaimDesk
    github: GitHubApp
    reports: WorkerReports
    slot_labels: SlotLabels
    check_wait: CheckWait
    keys: Keys
    clock: Callable[[], datetime]
    policy_gate: PolicyGate | None = None


def deps_from_state(request: Request) -> WorkerDeps:
    """Read the dependencies from `app.state` (set by `create_app`)."""
    state = request.app.state
    return WorkerDeps(
        settings=state.settings,
        cplat=state.cplat,
        claims=state.claims,
        github=state.github,
        reports=state.reports,
        slot_labels=state.slot_labels,
        check_wait=state.check_wait,
        keys=state.keys,
        clock=getattr(state, "clock", None) or (lambda: datetime.now(UTC)),
        policy_gate=getattr(state, "policy_gate", None),
    )


class ClaimRequest(BaseModel):
    worker_id: WorkerId


class TokenRequest(BaseModel):
    worker_id: WorkerId


class OutcomeBody(BaseModel):
    model_config = ConfigDict(extra="allow")

    schema_: Literal[1] = Field(alias="schema")
    outcome: Literal["ready-to-land", "done", "escalated", "unfinished", "usage-limit"]
    admission_value: str | None = Field(default=None, max_length=4096)
    claim_id: str


class CheckItem(BaseModel):
    name: str
    status: Literal["ok", "fail"]
    fix: str | None = Field(default=None, max_length=200)


class ChecksBody(BaseModel):
    sdlc_foundry_version: str
    checks: list[CheckItem]
    claude_credential_expires_at: str | None = None


def _one_line(text: str) -> str:
    one = " ".join(text.split())
    return one.encode("ascii", "replace").decode("ascii")


def _utc(value: str) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _expected_value(deps: WorkerDeps, repo: str, claim_id: str) -> str | None:
    item = keys_module.item_key_of_claim(claim_id)
    if item is None:
        return None
    return keys_module.admission_value(deps.keys, repo, item)


def _hold_landing(deps: WorkerDeps, claim_id: str, raw: bytes) -> bytes:
    """The outcome to report for a finished change. The dispatcher merges a `ready-to-land` unit
    even when its item is on hold, so such a unit is reported as waiting for the owner instead. The
    look at the item comes last, once the checks have ended: the dispatcher then merges at once."""
    repo = deps.settings.castline_line_repo or ""
    item = items.from_key(repo, keys_module.item_key_of_claim(claim_id) or "")
    if item is None or item.number is None:
        return raw
    doc = json.loads(raw)
    change = str(doc.get("pull_request") or "the change")
    if deps.check_wait.must_wait(claim_id, repo, change, deps.github, deps.cplat, deps.clock()):
        raise ApiError(503, "checks_running", f"the checks of {change} still run; retry")
    reason = admission.landing_hold(repo, item.number, deps.github, deps.cplat, deps.keys)
    if reason is None:
        return raw
    doc["outcome"] = "escalated"
    doc["escalation"] = {
        "cause": "decision",
        "reason": f"{reason}: {change} was built from the text as it was at triage and is not "
        "merged. Should it be merged as it is, or what should change?",
    }
    log.warning("landing held: claim %s: %s", claim_id, reason)
    return json.dumps(doc).encode()


def worker_router(
    deps: Callable[[Request], WorkerDeps] = deps_from_state,
) -> APIRouter:
    """The four worker calls; `deps` resolves the dependencies per request."""
    router = APIRouter(dependencies=[Depends(require_worker)])

    @router.post("/v1/slots/claim")
    async def claim(body: ClaimRequest, request: Request) -> Response:
        d = deps(request)
        await run_in_threadpool(d.slot_labels.asks_for_work, body.worker_id)
        if d.policy_gate is not None:
            try:
                policy = await run_in_threadpool(d.policy_gate.check)
            except CplatError as exc:
                raise ApiError(503, "dispatcher_failed", exc.message) from exc
            if policy is not None:
                return Response(status_code=204, headers={"X-Castline-Reason": policy})
        try:
            result = await run_in_threadpool(d.claims.claim)
        except ClaimBusyError as exc:
            raise ApiError(503, "dispatcher_busy", "a claim is still running; retry") from exc
        except CplatError as exc:
            raise ApiError(503, "dispatcher_failed", exc.message) from exc
        if result.document.get("claim", True) is None:
            return Response(
                status_code=204, headers={"X-Castline-Reason": _one_line(result.reason)}
            )
        claim_id = result.claim_id
        if claim_id:
            d.slot_labels.set(claim_id, body.worker_id)
        return Response(content=result.raw.encode(), media_type="application/json")

    @router.post("/v1/claims/{claim_id}/outcome")
    async def outcome(claim_id: str, body: OutcomeBody, request: Request) -> dict[str, str]:
        d = deps(request)
        header = admission_header(request)
        expected = _expected_value(d, d.settings.castline_line_repo or "", claim_id)
        if (
            header is None
            or expected is None
            or not keys_module.same(header, expected)
            or not keys_module.same(body.admission_value, header)
            or body.claim_id != claim_id
        ):
            raise not_held(claim_id)
        raw = await request.body()
        if body.outcome == "ready-to-land":
            try:
                raw = await run_in_threadpool(_hold_landing, d, claim_id, raw)
            except GitHubUnavailable as exc:
                raise ApiError(503, "github_unavailable", "GitHub did not answer; retry") from exc
            except CplatError as exc:
                raise ApiError(503, "dispatcher_failed", exc.message) from exc
        directory = d.settings.outcomes
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / f"{claim_id}.{uuid.uuid4()}.json"
        path.write_bytes(raw)
        try:
            report = await run_in_threadpool(d.cplat.report, path)
        except CplatError as exc:
            raise ApiError(503, "dispatcher_failed", exc.message) from exc
        match report.outcome:
            case "reported" | "already reported" | "stale":
                return {"result": report.outcome}
            case "not_held":
                raise not_held(claim_id)
            case "refused":
                raise ApiError(409, "outcome_refused", report.message)
            case _:
                raise ApiError(
                    503, "dispatcher_busy", report.message or "the report is still running; retry"
                )

    @router.post("/v1/claims/{claim_id}/token", status_code=201)
    async def token(claim_id: str, body: TokenRequest, request: Request) -> dict[str, Any]:
        d = deps(request)
        header = admission_header(request)
        if header is None:
            raise not_held(claim_id)
        try:
            status = await run_in_threadpool(d.cplat.status)
        except CplatError as exc:
            raise ApiError(503, "dispatcher_failed", exc.message) from exc
        slots = status.get("slots")
        remote = slots.get("remote") if isinstance(slots, dict) else None
        entries = [e for e in remote or [] if isinstance(e, dict) and e.get("claim_id") == claim_id]
        if not entries or entries[0].get("phase") != "building":
            raise not_held(claim_id)
        entry = entries[0]
        lease = _utc(str(entry.get("lease_expires_at") or ""))
        if lease is None or lease <= d.clock():
            raise not_held(claim_id)
        repo = str(entry.get("repo") or status.get("repo") or "")
        if not keys_module.same(header, _expected_value(d, repo, claim_id)):
            raise not_held(claim_id)
        if not repo or repo in (d.settings.cplat_runs_repo, d.settings.castline_system_repo):
            log.error("unit token refused: claim %s is for the protected repo %s", claim_id, repo)
            raise ApiError(500, "configuration_error", "the claim names a repo no token may cover")
        try:
            unit = await run_in_threadpool(d.github.unit_token, repo)
        except GitHubUnavailable as exc:
            raise ApiError(503, "github_unavailable", "GitHub did not answer; retry") from exc
        return {
            "token": unit.token,
            "expires_at": unit.expires_at,
            "repos": list(unit.repos),
            "permissions": unit.permissions,
        }

    @router.post("/v1/workers/{worker_id}/checks", status_code=204)
    async def checks(
        worker_id: Annotated[str, Path(min_length=1, max_length=253)],
        body: ChecksBody,
        request: Request,
    ) -> Response:
        d = deps(request)
        received = d.clock().astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        await run_in_threadpool(
            d.reports.save, worker_id, {**body.model_dump(), "worker_id": worker_id}, received
        )
        return Response(status_code=204)

    return router
