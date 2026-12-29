"""Error envelope: `{"detail": {"code", "message"}}`; 422 stays FastAPI's native body."""

from __future__ import annotations

import structlog
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

log = structlog.get_logger()


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


async def _handle(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, ApiError)  # nosec B101 - type narrowing only
    if exc.status >= 500:  # callers log only the code, so the reason would be lost
        log.warning("request_failed", path=request.url.path, code=exc.code, reason=exc.message)
    return JSONResponse(
        status_code=exc.status,
        content={"detail": {"code": exc.code, "message": exc.message}},
    )


def install_handlers(app: FastAPI) -> None:
    app.add_exception_handler(ApiError, _handle)
