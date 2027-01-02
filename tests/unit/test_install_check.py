"""Install check and GET /v1/check (AC-001.11, AC-001.9)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from castline_control.api.check import check_router
from castline_control.cplat import CplatError
from castline_control.github_app import GitHubUnavailable
from castline_control.install_check import Check, run_checks
from castline_control.settings import Settings
from castline_control.worker_reports import WorkerReports

LINE = "ika100/line"
STORE = "ika100/runs"
NOW = datetime(2026, 12, 24, 12, 5, tzinfo=UTC)


class FakeGH:
    def __init__(self) -> None:
        self.app_ok = True
        self.installed = {LINE, STORE}
        self.private = True
        self.contents = "write"
        self.protected = True
        self.scanning = "enabled"
        self.administration = True
        self.store_down = False
        self.default_branch = "main"

    def control_token(self) -> str:
        return "tok"

    def settings_token(self, repo: str) -> str:
        assert repo == LINE
        if not self.administration:
            raise GitHubUnavailable("GitHub refused the token: 422")
        return "settings"

    def _resp(self, status: int, data: Any) -> httpx.Response:
        return httpx.Response(status, json=data)

    def api(self, method: str, path: str, *, token: str | None = None, **_: Any) -> httpx.Response:
        if self.store_down and path.startswith(f"/repos/{STORE}"):
            raise GitHubUnavailable("down")
        if path == "/app":
            return self._resp(200 if self.app_ok else 401, {})
        if path.endswith("/installation"):
            repo = path.removeprefix("/repos/").removesuffix("/installation")
            if repo in self.installed:
                return self._resp(200, {"permissions": {"contents": self.contents}})
            return self._resp(404, {})
        if path == f"/repos/{STORE}":
            return self._resp(200, {"private": self.private})
        if path == f"/repos/{LINE}":
            if token != "settings":  # GitHub leaves the block out without Administration: read
                return self._resp(200, {"default_branch": self.default_branch})
            sec = {"status": self.scanning}
            return self._resp(
                200,
                {
                    "default_branch": self.default_branch,
                    "security_and_analysis": {
                        "secret_scanning": sec,
                        "secret_scanning_push_protection": sec,
                    },
                },
            )
        if path == f"/repos/{LINE}/branches/{self.default_branch}/protection":
            if token != "settings":
                return self._resp(403, {})
            return self._resp(200 if self.protected else 404, {})
        return self._resp(404, {})

    def get_all(self, path: str, **_: Any) -> list[Any]:
        return [{"full_name": r} for r in sorted(self.installed)]


class FakeCplat:
    def __init__(self) -> None:
        self.limit: float | None = None
        self.plan: dict[str, Any] | None = {"mode": "plan"}
        self.error: str | None = None

    def status(self) -> dict[str, Any]:
        if self.error:
            raise CplatError(self.error)
        return {"plan": self.plan, "cost": {"limit_usd": self.limit}}


def settings(**over: Any) -> Settings:
    values: dict[str, Any] = {
        "castline_repos": LINE,
        "cplat_runs_repo": STORE,
        "claude_code_oauth_token": "t",
        "castline_claude_auth": "subscription",
    }
    values.update(over)
    return Settings(**values)


def report(reports: WorkerReports, worker: str = "w1", checks: list[dict[str, Any]] | None = None):
    body = {"checks": checks if checks is not None else [], "worker_id": worker}
    reports.save(worker, body, "2026-12-24T12:00:00Z")


def by_name(checks: list[Check]) -> dict[str, Check]:
    return {c.name: c for c in checks}


@pytest.fixture
def gh() -> FakeGH:
    return FakeGH()


@pytest.fixture
def cp() -> FakeCplat:
    return FakeCplat()


@pytest.fixture
def reports(tmp_path: Path) -> WorkerReports:
    return WorkerReports(tmp_path / "workers")


def run(s: Settings, gh: FakeGH, cp: FakeCplat, reports: WorkerReports) -> list[Check]:
    return run_checks(s, gh, cp, reports, NOW)  # type: ignore[arg-type]


def test_all_ok_in_the_design_order(gh: FakeGH, cp: FakeCplat, reports: WorkerReports) -> None:
    report(reports, checks=[{"name": "allowlisted host", "status": "ok", "fix": None}])
    checks = run(settings(), gh, cp, reports)
    assert [c.name for c in checks] == [
        "claude auth mode",
        "github app key",
        f"app installed on {LINE}",
        f"app installed on {STORE}",
        "run store setting",
        "run store private",
        "run store writable",
        "branch protection on main",
        "secret scanning and push protection",
        "budget policy",
        "claude credential (control)",
        "w1: allowlisted host",
        "worker reports",
    ]
    assert all(c.status == "ok" for c in checks)


def test_every_failure_is_listed_with_a_fix_in_one_run(
    gh: FakeGH, cp: FakeCplat, reports: WorkerReports
) -> None:
    gh.app_ok = False
    gh.installed = set()
    gh.private = False
    gh.protected = False
    gh.scanning = "disabled"
    cp.plan = None
    checks = by_name(run(settings(claude_code_oauth_token=None), gh, cp, reports))
    failing = {n for n, c in checks.items() if c.status == "fail"}
    assert failing == {
        "github app key",
        f"app installed on {LINE}",
        f"app installed on {STORE}",
        "run store private",
        "run store writable",
        "branch protection on main",
        "secret scanning and push protection",
        "budget policy",
        "claude credential (control)",
        "worker reports",
    }
    assert all(0 < len(checks[n].fix) <= 200 for n in failing)
    assert checks[f"app installed on {LINE}"].fix == f"install the GitHub App on {LINE}"
    assert checks["run store private"].fix == f"make {STORE} private"


def test_settings_the_app_may_not_read_name_the_permission(
    gh: FakeGH, cp: FakeCplat, reports: WorkerReports
) -> None:
    """The repo is fine: the fix is the App's permission, not the repo's settings."""
    gh.administration = False
    checks = by_name(run(settings(), gh, cp, reports))
    failing = {n: c.fix for n, c in checks.items() if c.status == "fail" and n != "worker reports"}
    assert set(failing) == {"branch protection on main", "secret scanning and push protection"}
    assert all("Administration: read" in fix for fix in failing.values())


def test_store_setting_unset_fails_only_the_store_checks(
    gh: FakeGH, cp: FakeCplat, reports: WorkerReports
) -> None:
    checks = by_name(run(settings(cplat_runs_repo=None), gh, cp, reports))
    assert "CPLAT_RUNS_REPO" in checks["run store setting"].fix
    assert checks["run store setting"].status == "fail"
    for ok in ("github app key", f"app installed on {LINE}", "branch protection on main"):
        assert checks[ok].status == "ok"


def test_writable_needs_contents_write(gh: FakeGH, cp: FakeCplat, reports: WorkerReports) -> None:
    gh.contents = "read"
    checks = by_name(run(settings(), gh, cp, reports))
    assert checks["run store writable"].status == "fail"
    assert checks["run store writable"].fix == f"grant the App Contents: write on {STORE}"


def test_unreachable_store_fails_its_checks_and_nothing_else(
    gh: FakeGH, cp: FakeCplat, reports: WorkerReports
) -> None:
    gh.store_down = True
    checks = by_name(run(settings(), gh, cp, reports))
    assert checks["run store private"].status == "fail"
    assert STORE in checks["run store private"].fix
    assert checks["github app key"].status == "ok"
    assert checks["branch protection on main"].status == "ok"


def test_budget_failure_uses_the_cplat_error(
    gh: FakeGH, cp: FakeCplat, reports: WorkerReports
) -> None:
    cp.error = "dispatch state unreadable\nmore"
    check = by_name(run(settings(), gh, cp, reports))["budget policy"]
    assert (check.status, check.fix) == ("fail", "dispatch state unreadable")


def test_protection_follows_the_default_branch(
    gh: FakeGH, cp: FakeCplat, reports: WorkerReports
) -> None:
    gh.default_branch = "trunk"
    gh.protected = False
    check = by_name(run(settings(), gh, cp, reports))["branch protection on main"]
    assert check.status == "fail"
    assert check.fix.startswith(f"protect trunk of {LINE}")


def test_worker_checks_pass_through_and_long_fix_is_cut(
    gh: FakeGH, cp: FakeCplat, reports: WorkerReports
) -> None:
    report(
        reports,
        "w1",
        [
            {"name": "claude credential", "status": "fail", "fix": "run setup-token"},
            {"name": "allowlisted host", "status": "fail", "fix": "x" * 300},
        ],
    )
    checks = by_name(run(settings(), gh, cp, reports))
    assert checks["w1: claude credential"] == Check(
        "w1: claude credential", "fail", "run setup-token"
    )
    assert len(checks["w1: allowlisted host"].fix) == 200
    assert checks["worker reports"].status == "ok"


def test_missing_reports_fail_with_the_start_fix(
    gh: FakeGH, cp: FakeCplat, reports: WorkerReports
) -> None:
    check = by_name(run(settings(), gh, cp, reports))["worker reports"]
    assert check.status == "fail"
    assert "start the workers" in check.fix


def test_router_returns_passed_and_checks(
    gh: FakeGH, cp: FakeCplat, reports: WorkerReports
) -> None:
    from castline_control.owner_auth import require_owner

    class Deps:
        pass

    deps = Deps()
    deps.settings = settings()  # type: ignore[attr-defined]
    deps.github = gh  # type: ignore[attr-defined]
    deps.cplat = cp  # type: ignore[attr-defined]
    deps.reports = reports  # type: ignore[attr-defined]
    deps.clock = lambda: NOW  # type: ignore[attr-defined]
    app = FastAPI()
    app.include_router(check_router(deps))
    app.dependency_overrides[require_owner] = lambda: None
    client = TestClient(app)
    doc = client.get("/v1/check").json()
    assert doc["passed"] is False  # no worker reports
    assert {"name", "status", "fix"} == set(doc["checks"][0])
    report(reports)
    assert client.get("/v1/check").json()["passed"] is True


def test_claude_credential_row_follows_the_mode(
    gh: FakeGH, cp: FakeCplat, reports: WorkerReports
) -> None:
    def row(**over: Any) -> Check:
        return by_name(run(settings(**over), gh, cp, reports))["claude credential (control)"]

    assert row().status == "ok"
    bad = row(claude_code_oauth_token=None, anthropic_api_key="k")
    assert bad.fix == "set CLAUDE_CODE_OAUTH_TOKEN (from claude setup-token)"
    api = row(castline_claude_auth="api-key", claude_code_oauth_token=None, anthropic_api_key="k")
    assert api.status == "ok"
    assert row(castline_claude_auth="api-key").fix == "set ANTHROPIC_API_KEY"


def test_a_subscription_without_a_budget_passes(
    gh: FakeGH, cp: FakeCplat, reports: WorkerReports
) -> None:
    report(reports)
    checks = run(settings(), gh, cp, reports)
    assert all(c.status == "ok" for c in checks)
    assert "daily budget setting" not in {c.name for c in checks}


def test_api_key_without_a_daily_budget_fails_setting_and_policy(
    gh: FakeGH, cp: FakeCplat, reports: WorkerReports
) -> None:
    cp.plan = None
    cp.limit = 20.0
    checks = by_name(run(settings(castline_claude_auth="api-key"), gh, cp, reports))
    assert checks["daily budget setting"].status == "fail"
    assert "CASTLINE_DAILY_BUDGET_USD" in checks["daily budget setting"].fix
    assert checks["budget policy"].status == "fail"
    assert checks["budget policy"].fix == (
        "set budget to {mode: cost, usd_per_day: <daily budget>} in .platform/dispatch.yml "
        f"of {LINE}, or re-run the install with its value"
    )


def test_each_policy_mismatch_gives_the_contract_fix(
    gh: FakeGH, cp: FakeCplat, reports: WorkerReports
) -> None:
    api = settings(castline_claude_auth="api-key", castline_daily_budget_usd="20")
    api_fix = (
        f"set budget to {{mode: cost, usd_per_day: 20}} in .platform/dispatch.yml of {LINE}, "
        "or re-run the install with its value"
    )
    cp.plan = None
    cp.limit = 10.0
    assert by_name(run(api, gh, cp, reports))["budget policy"].fix == api_fix
    cp.limit = 20.0
    assert by_name(run(api, gh, cp, reports))["budget policy"].status == "ok"
    cp.plan = {"mode": "plan"}
    cp.limit = None
    assert by_name(run(api, gh, cp, reports))["budget policy"].fix == api_fix
    cp.limit = 20.0
    bad = by_name(run(settings(), gh, cp, reports))["budget policy"]
    assert bad.fix == (
        "set budget to {mode: plan} without usd_per_day, usd_per_month and tokens_per_day "
        f"in .platform/dispatch.yml of {LINE}"
    )


def test_a_missing_auth_mode_fails_its_row_the_credential_and_the_policy(
    gh: FakeGH, cp: FakeCplat, reports: WorkerReports
) -> None:
    checks = by_name(run(settings(castline_claude_auth=None), gh, cp, reports))
    failing = {n for n, c in checks.items() if c.status == "fail"}
    assert {"claude auth mode", "claude credential (control)", "budget policy"} <= failing
    assert "daily budget setting" not in checks
    assert checks["github app key"].status == "ok"
    assert "CASTLINE_CLAUDE_AUTH" in checks["budget policy"].fix
    assert "subscription or api-key" in checks["claude auth mode"].fix
    assert checks["claude credential (control)"].fix == (
        "set CASTLINE_CLAUDE_AUTH first, then the credential of that mode"
    )


def test_a_replaced_worker_is_not_checked(tmp_path: Path) -> None:
    reports = WorkerReports(tmp_path / "workers")
    old = (NOW - timedelta(hours=9)).isoformat()
    reports.save("w-old", {"checks": [{"name": "proxy_github", "status": "fail"}]}, old)
    checks = run_checks(settings(), FakeGH(), FakeCplat(), reports, NOW)  # type: ignore[arg-type]
    assert not [c for c in checks if c.name.startswith("w-old")]
    assert [c.status for c in checks if c.name == "worker reports"] == ["fail"]
