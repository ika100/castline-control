"""Clone and fast-forward the line repo and its system repo under the state volume."""

from __future__ import annotations

import re
import shutil
from collections.abc import Callable
from pathlib import Path

from castline_control.cplat import CplatError, call_env, clone_path
from castline_control.runner import Result, Runner
from castline_control.settings import Settings

CLONE_TIMEOUT = 300.0
GIT_TIMEOUT = 120.0
_REPO = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")


def system_repo_of(app_file: Path) -> str | None:
    """`gitops_apps[0]` of a `.platform-app.yml` (a scalar or a mapping with `repo`)."""
    try:
        lines = app_file.read_text().splitlines()
    except OSError:
        return None
    in_list = False
    for line in lines:
        if not in_list:
            in_list = line.strip() == "gitops_apps:"
            continue
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if not stripped.startswith("-"):
            return None
        item = stripped[1:].strip()
        if item.startswith("repo:"):
            item = item.removeprefix("repo:").strip()
        item = item.strip("'\"")
        return item if _REPO.fullmatch(item) else None
    return None


class RepoSync:
    def __init__(
        self, runner: Runner, settings: Settings, token_provider: Callable[[], str]
    ) -> None:
        self._runner = runner
        self._settings = settings
        self._token = token_provider

    @property
    def line_clone(self) -> Path:
        return clone_path(self._settings, self._settings.castline_line_repo or "")

    @property
    def system_clone(self) -> Path | None:
        """The clone of the line repo's system repo, when it exists."""
        repo = system_repo_of(self.line_clone / ".platform-app.yml")
        if repo is None:
            return None
        path = clone_path(self._settings, repo)
        return path if path.exists() else None

    def _git(self, args: list[str], *, cwd: Path | None, timeout: float) -> Result:
        return self._runner.run(
            ["git", *args],
            timeout=timeout,
            env=call_env(self._settings, self._token()),
            cwd=cwd,
        )

    def _clone(self, repo: str) -> None:
        dest = clone_path(self._settings, repo)
        fresh = dest.with_name(dest.name + ".new")
        shutil.rmtree(fresh, ignore_errors=True)
        dest.parent.mkdir(parents=True, exist_ok=True)
        url = f"https://github.com/{repo}.git"
        result = self._git(["clone", url, str(fresh)], cwd=None, timeout=CLONE_TIMEOUT)
        if result.returncode != 0:
            shutil.rmtree(fresh, ignore_errors=True)
            first = (result.stderr.strip().splitlines() or [f"git clone of {repo} failed"])[0]
            raise CplatError(first, result.returncode)
        shutil.rmtree(dest, ignore_errors=True)
        fresh.rename(dest)

    def _ensure_one(self, repo: str) -> None:
        if not (clone_path(self._settings, repo) / ".git").exists():
            self._clone(repo)

    def ensure(self) -> None:
        """Clone the line repo, and its system repo when `.platform-app.yml` names one."""
        line = self._settings.castline_line_repo
        if not line:
            raise CplatError("CASTLINE_LINE_REPO is not set")
        self._ensure_one(line)
        system = system_repo_of(self.line_clone / ".platform-app.yml")
        if system:
            self._ensure_one(system)

    def _refresh_one(self, repo: str) -> None:
        path = clone_path(self._settings, repo)
        if not (path / ".git").exists():
            self._clone(repo)
            return
        fetched = self._git(["fetch", "origin"], cwd=path, timeout=GIT_TIMEOUT)
        if fetched.returncode != 0:  # a network failure must not cost the clone
            first = (fetched.stderr.strip().splitlines() or [f"git fetch of {repo} failed"])[0]
            raise CplatError(first, fetched.returncode)
        merged: Result | None = None
        head = self._git(
            ["symbolic-ref", "--short", "refs/remotes/origin/HEAD"], cwd=path, timeout=GIT_TIMEOUT
        )
        if head.returncode == 0 and head.stdout.strip():
            merged = self._git(
                ["merge", "--ff-only", head.stdout.strip()], cwd=path, timeout=GIT_TIMEOUT
            )
        if merged is None or merged.returncode != 0:
            self._clone(repo)

    def refresh(self) -> None:
        """Fast-forward each clone to origin's default branch; re-clone when that fails."""
        line = self._settings.castline_line_repo
        if not line:
            raise CplatError("CASTLINE_LINE_REPO is not set")
        self._refresh_one(line)
        system = system_repo_of(self.line_clone / ".platform-app.yml")
        if system:
            self._refresh_one(system)
