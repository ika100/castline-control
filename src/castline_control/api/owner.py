"""Owner calls: status, pause, resume, answer. Every route sits behind `require_owner`.

Dependencies come from `app.state` (or from `deps` when one is given): `settings`, `cplat`,
`github` (GitHubApp), `keys` (Keys), `reports` (WorkerReports), `slot_labels` (SlotLabels), `clock`.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from castline_control import admission, items, status_view
from castline_control.cplat import Cplat, CplatError
from castline_control.errors import ApiError
from castline_control.github_app import GitHubUnavailable
from castline_control.owner_auth import require_owner


class AnswerBody(BaseModel):
    text: str = Field(min_length=1, max_length=4000)


def _failed(exc: CplatError) -> ApiError:
    return ApiError(503, "dispatcher_failed", exc.message)


def _unknown(item_id: str) -> ApiError:
    return ApiError(404, "unknown_item", f"unknown item {item_id}")


def _github_down() -> ApiError:
    return ApiError(503, "github_unavailable", "GitHub did not answer; try again")


def owner_router(deps: Any = None) -> APIRouter:
    router = APIRouter(dependencies=[Depends(require_owner)])

    def dep(request: Request) -> Any:
        return deps if deps is not None else request.app.state

    def now_of(d: Any) -> datetime:
        clock = getattr(d, "clock", None)
        return clock() if clock is not None else datetime.now(UTC)

    def snapshot(d: Any) -> tuple[dict[str, Any], dict[str, Any]]:
        # status and needs are two dispatcher commands of a few seconds each: run side by side, so
        # an owner call stays well inside castline-ctl's 10 s
        cplat: Cplat = d.cplat
        with ThreadPoolExecutor(max_workers=2) as pool:
            status, needs = pool.submit(cplat.status), pool.submit(cplat.needs)
            try:
                return status.result(), needs.result()
            except CplatError as exc:
                raise _failed(exc) from exc

    @router.get("/v1/status")
    def get_status(request: Request) -> dict[str, Any]:
        d = dep(request)
        status, needs = snapshot(d)
        return status_view.build(
            status,
            needs,
            d.reports.current(now_of(d)),
            d.settings,
            lambda: now_of(d),
            getattr(d, "slot_labels", None),
        )

    def line_state_after(d: Any, action: str) -> dict[str, str]:
        cplat: Cplat = d.cplat
        try:
            if action == "pause":
                cplat.pause_drain()
            else:
                cplat.resume()
            status = cplat.status()
        except CplatError as exc:
            raise _failed(exc) from exc
        return {"line_state": status_view.line_state(status)}

    @router.post("/v1/line/pause")
    def pause(request: Request) -> dict[str, str]:
        return line_state_after(dep(request), "pause")

    @router.post("/v1/line/resume")
    def resume(request: Request) -> dict[str, str]:
        return line_state_after(dep(request), "resume")

    @router.post("/v1/items/{item_id:path}/answer")
    def answer(item_id: str, body: AnswerBody, request: Request) -> dict[str, str]:
        d = dep(request)
        settings = d.settings
        item = items.parse(item_id)
        if item is None or item.repo != settings.castline_line_repo:
            raise _unknown(item_id)
        if item.kind == "spec":
            specs = d.cplat.line_clone / "docs" / "specs"
            if not any(p.is_dir() for p in specs.glob(f"{item.spec}-*")):
                raise _unknown(item_id)
        status, needs = snapshot(d)
        if item.kind == "issue" and not items.known(item, status, needs):
            _require_issue(d, item, item_id)
        waits = items.waits_for_answer(item, needs)
        held = not waits and items.held_by_edit(item, needs)
        if items.building(item, status) or not (waits or held):
            state = items.state_of(item, status, needs)
            raise ApiError(409, "not_waiting", f"item {item_id} is {state}, it waits for no answer")
        if item.number is not None:
            # first, so the next claim finds it; the dispatcher hands an answer on only for a spec
            question = admission.HELD_QUESTION if held else items.question_of(item, needs)
            try:
                gone = (
                    admission.frozen_text_gone(item.repo, item.number, d.github, d.keys)
                    if held
                    else None
                )
                if gone:
                    raise ApiError(409, "not_waiting", gone)
                admission.record_answer(
                    item.repo, item.number, question, body.text, d.github, d.keys
                )
            except GitHubUnavailable as exc:
                raise _github_down() from exc
        try:
            if held:  # never built: the dispatcher has no stop to answer, only a hold to clear
                d.cplat.release(item.key)
                delivered = True
            else:
                delivered = d.cplat.answer(items.cplat_item(item), body.text)
        except CplatError as exc:
            raise _failed(exc) from exc
        if not delivered:
            raise ApiError(
                503, "dispatcher_busy", "the answer is still being delivered; check the status"
            )
        return {"item_id": items.format_item(item), "state": "answered"}

    def _require_issue(d: Any, item: items.Item, item_id: str) -> None:
        try:
            response = d.github.api(
                "GET",
                f"/repos/{item.repo}/issues/{item.number}",
                token=d.github.control_token(),
            )
        except GitHubUnavailable as exc:
            raise _github_down() from exc
        if response.status_code == 404:
            raise _unknown(item_id)

    return router
