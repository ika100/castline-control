"""Install check: every piece of the installation, each isolated, in the design's order."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from castline_control.cplat import Cplat, CplatError
from castline_control.github_app import GitHubApp
from castline_control.settings import Settings
from castline_control.worker_reports import WorkerReports

MAX_FIX = 200


@dataclass(frozen=True)
class Check:
    name: str
    status: str  # "ok" | "fail"
    fix: str = ""


def _fix(text: str) -> str:
    """One line, at most 200 characters."""
    line = " ".join(text.split())
    return line if len(line) <= MAX_FIX else line[: MAX_FIX - 3] + "..."


def _run(name: str, fix: str, test: Callable[[], bool | str]) -> Check:
    """`test` returns True when ok (or a replacement fix text when failing); raising fails."""
    try:
        outcome = test()
    except Exception:  # noqa: BLE001 - one failing check never stops the others
        return Check(name, "fail", _fix(fix))
    if outcome is True:
        return Check(name, "ok", "")
    return Check(name, "fail", _fix(outcome if isinstance(outcome, str) and outcome else fix))


def _repo_doc(gh: GitHubApp, repo: str) -> dict[str, Any]:
    response = gh.api("GET", f"/repos/{repo}", token=gh.control_token())
    if response.status_code != 200:
        raise ValueError(f"GET /repos/{repo} answered {response.status_code}")
    doc: dict[str, Any] = response.json()
    return doc


def run_checks(
    settings: Settings, gh: GitHubApp, cplat: Cplat, reports: WorkerReports, now: datetime
) -> list[Check]:
    line = settings.castline_line_repo or ""
    store = settings.cplat_runs_repo or ""
    checks: list[Check] = []
    add = checks.append

    add(
        _run(
            "github app key",
            "set CASTLINE_GITHUB_APP_ID and CASTLINE_GITHUB_APP_PRIVATE_KEY to the App's id "
            "and a current private key",
            lambda: gh.api("GET", "/app").status_code == 200,
        )
    )

    def installed(repo: str) -> Callable[[], bool]:
        return lambda: gh.api("GET", f"/repos/{repo}/installation").status_code == 200

    for repo in dict.fromkeys(r for r in (line, store) if r):
        add(_run(f"app installed on {repo}", f"install the GitHub App on {repo}", installed(repo)))

    set_fix = "set CPLAT_RUNS_REPO to the private run store owner/name"
    add(_run("run store setting", set_fix, lambda: bool(store)))

    def store_private() -> bool:
        return bool(store) and _repo_doc(gh, store).get("private") is True

    add(_run("run store private", f"make {store} private" if store else set_fix, store_private))

    def store_writable() -> bool:
        if not store:
            return False
        response = gh.api("GET", f"/repos/{store}/installation")
        if response.status_code != 200:
            return False
        if (response.json().get("permissions") or {}).get("contents") != "write":
            return False
        token = gh.control_token()
        repos = gh.get_all("/installation/repositories", token=token, key="repositories")
        return any(r.get("full_name") == store for r in repos)

    add(
        _run(
            "run store writable",
            f"grant the App Contents: write on {store}" if store else set_fix,
            store_writable,
        )
    )

    default_branch = "main"
    try:
        default_branch = str(_repo_doc(gh, line).get("default_branch") or "main")
    except Exception:  # noqa: BLE001 - the checks below then fail with their fixes
        default_branch = "main"

    # GitHub shows both settings only to a token with Administration: read, which control's own
    # token never has; when the App lacks it, the fix is the permission, not the repo's settings
    reader: str | None = None
    try:
        reader = gh.settings_token(line)
    except Exception:  # noqa: BLE001 - both checks below then fail with this fix
        reader = None
    permission_fix = f"grant the GitHub App Administration: read, to see the settings of {line}"

    def protected() -> bool | str:
        if reader is None:
            return permission_fix
        path = f"/repos/{line}/branches/{default_branch}/protection"
        return gh.api("GET", path, token=reader).status_code == 200

    add(
        _run(
            "branch protection on main",
            f"protect {default_branch} of {line}: require pull requests and status checks",
            protected,
        )
    )

    def scanning() -> bool | str:
        if reader is None:
            return permission_fix
        doc = gh.api("GET", f"/repos/{line}", token=reader).json()
        sec = doc.get("security_and_analysis") or {}
        return all(
            (sec.get(key) or {}).get("status") == "enabled"
            for key in ("secret_scanning", "secret_scanning_push_protection")
        )

    add(
        _run(
            "secret scanning and push protection",
            f"enable secret scanning and push protection on {line}",
            scanning,
        )
    )

    budget_fix = f"set budget.usd_per_day in .platform/dispatch.yml of {line}"

    def budget() -> bool | str:
        try:
            status = cplat.status()
        except CplatError as exc:
            return exc.message.splitlines()[0] if exc.message else False
        limit = (status.get("cost") or {}).get("limit_usd")
        return isinstance(limit, int | float) and limit > 0

    add(_run("daily budget setting", budget_fix, budget))

    add(
        _run(
            "claude credential (control)",
            "set CLAUDE_CODE_OAUTH_TOKEN (subscription, from claude setup-token) "
            "or ANTHROPIC_API_KEY (api-key)",
            lambda: bool(settings.claude_code_oauth_token or settings.anthropic_api_key),
        )
    )

    stored = reports.current(now)
    for report in stored:
        for item in report.body.get("checks") or []:
            if not isinstance(item, dict):
                continue
            ok = item.get("status") == "ok"
            add(
                Check(
                    f"{report.worker_id}: {item.get('name')}",
                    "ok" if ok else "fail",
                    "" if ok else _fix(str(item.get("fix") or "see the worker's check")),
                )
            )
    add(
        _run(
            "worker reports",
            "start the workers; each reports its checks when it starts",
            lambda: bool(stored),
        )
    )
    return checks
