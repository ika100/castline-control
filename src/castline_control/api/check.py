"""`GET /v1/check`: the install check, behind `require_owner`."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from fastapi import APIRouter, Depends, Request

from castline_control.install_check import run_checks
from castline_control.owner_auth import require_owner


def check_router(deps: Any = None) -> APIRouter:
    router = APIRouter(dependencies=[Depends(require_owner)])

    @router.get("/v1/check")
    def get_check(request: Request) -> dict[str, Any]:
        d = deps if deps is not None else request.app.state
        checks = run_checks(d.settings, d.github, d.cplat, d.reports)
        return {
            "passed": all(c.status == "ok" for c in checks),
            "checks": [asdict(c) for c in checks],
        }

    return router
