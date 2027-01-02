"""FastAPI entry point for castline-control: `create_app` wires routers, clone and ticker."""

from __future__ import annotations

import os
import threading
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime

import httpx
import structlog
from fastapi import FastAPI
from fastapi.responses import JSONResponse, Response
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from pydantic import BaseModel

from . import __version__
from .api.check import check_router
from .api.owner import owner_router
from .api.worker import worker_router
from .budget_policy import PolicyGate
from .claim_desk import ClaimDesk
from .cplat import Cplat
from .errors import install_handlers
from .github_app import GitHubApp
from .keys import derive
from .landing import CheckWait
from .logging_config import configure_logging
from .metrics import MetricsMiddleware
from .notify_config import write_notify_config
from .repo_sync import RepoSync
from .runner import Runner, SubprocessRunner
from .settings import Settings
from .slot_labels import SlotLabels
from .ticker import Ticker
from .tracing import configure_tracing, tracing_enabled
from .worker_reports import WorkerReports

configure_logging(level=os.environ.get("LOG_LEVEL", "INFO"))
if tracing_enabled():
    configure_tracing()

log = structlog.get_logger()

GITHUB_API = "https://api.github.com"
UNMINTED_TOKEN = "unminted-placeholder"  # noqa: S105  # nosec B105 - not a credential


class HealthResponse(BaseModel):
    status: str


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _bootstrap(sync: RepoSync, ticker: Ticker, stop: threading.Event, period: float) -> None:
    """Clone the repos (retrying until it works), then start the ticker."""
    while not stop.is_set():
        try:
            sync.ensure()
        except Exception as exc:  # a failed clone is retried, never fatal
            log.warning("clone_failed", error=str(exc), error_type=type(exc).__name__)
            stop.wait(period)
            continue
        if not stop.is_set():
            ticker.start()
        return


def create_app(
    settings: Settings | None = None,
    *,
    runner: Runner | None = None,
    http: httpx.Client | None = None,
    clock: Callable[[], datetime] | None = None,
    background: bool = True,
) -> FastAPI:
    """Build the application; `background=False` starts neither the clone nor the ticker."""
    settings = settings or Settings()
    runner = runner or SubprocessRunner()
    clock = clock or _utc_now
    http = http or httpx.Client(base_url=GITHUB_API)
    if background:
        write_notify_config(settings)
        if len(settings.repos) > 1:
            log.warning(
                "extra_repos_ignored", serving=settings.repos[0], ignored=settings.repos[1:]
            )

    github = GitHubApp(
        http,
        settings.castline_github_app_id or "",
        settings.castline_github_app_private_key or "",
        clock,
        line_repo=settings.castline_line_repo,
        runs_repo=settings.cplat_runs_repo,
        system_repo=settings.castline_system_repo,
    )

    def control_token() -> str:
        """GH_TOKEN of the `cplat` and git processes; with `background=False` the runner is a
        test double, so a placeholder stands in and no installation token is minted for it."""
        return github.control_token() if background else UNMINTED_TOKEN

    cplat = Cplat(runner, settings, control_token)
    sync = RepoSync(runner, settings, control_token)
    keys = derive(settings.castline_github_app_private_key or "")
    ticker = Ticker(
        sync, cplat, github, keys, settings, float(max(settings.castline_tick_seconds, 1))
    )
    stop = threading.Event()

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        thread: threading.Thread | None = None
        missing = settings.missing()
        if background and missing:
            log.warning("not_ready", missing=missing)
        if background and not missing:
            period = float(max(settings.castline_tick_seconds, 1))
            thread = threading.Thread(
                target=_bootstrap, args=(sync, ticker, stop, period), name="bootstrap", daemon=True
            )
            thread.start()
        try:
            yield
        finally:
            stop.set()
            if thread is not None:
                thread.join(5.0)
            ticker.stop()

    app = FastAPI(title="castline-control", version=__version__, lifespan=lifespan)
    app.state.settings = settings
    app.state.runner = runner
    app.state.http = http
    app.state.clock = clock
    app.state.github = github
    app.state.cplat = cplat
    app.state.claims = ClaimDesk(cplat.claim, clock)
    app.state.sync = sync
    app.state.keys = keys
    app.state.reports = WorkerReports(settings.workers)
    app.state.slot_labels = SlotLabels(settings.slot_labels)
    app.state.check_wait = CheckWait()
    app.state.policy_gate = PolicyGate(cplat.status, settings)
    app.state.ticker = ticker

    app.add_middleware(MetricsMiddleware)
    if tracing_enabled():
        FastAPIInstrumentor.instrument_app(app)
    install_handlers(app)
    app.include_router(worker_router())
    app.include_router(owner_router())
    app.include_router(check_router())

    @app.get("/health", response_model=HealthResponse)
    def health() -> HealthResponse:
        """Liveness probe: 200 as long as the process is responding."""
        return HealthResponse(status="ok")

    @app.get("/ready")
    def ready() -> JSONResponse:
        """Readiness probe: 200 when nothing required is missing and the line clone exists."""
        missing = settings.missing()
        if missing:
            return JSONResponse(
                status_code=503, content={"status": "not ready", "missing": missing}
            )
        if not sync.line_clone.exists():
            return JSONResponse(
                status_code=503,
                content={"status": "not ready", "missing": ["line repo clone"]},
            )
        return JSONResponse(content={"status": "ready"})

    @app.get("/ping")
    def ping() -> dict[str, str]:
        """Simple ping endpoint."""
        return {"pong": "castline-control"}

    @app.get("/metrics")
    def metrics() -> Response:
        """Prometheus scrape endpoint."""
        return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)

    return app


app = create_app()
