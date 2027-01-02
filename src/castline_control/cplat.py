"""Typed wrappers of the `cplat` verbs control calls, with the contract's deadlines."""

from __future__ import annotations

import json
import os
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from castline_control.runner import Result, Runner
from castline_control.settings import Settings

CLAIM_TIMEOUT = 600.0  # a stopped claim can lose its item; workers wait less (claim_desk)
REPORT_TIMEOUT = 110.0
STATUS_TIMEOUT = 30.0
ANSWER_TIMEOUT = 120.0
SHORT_TIMEOUT = 30.0
HOLD_TIMEOUT = 60.0
NOTIFY_TIMEOUT = 120.0
LAST_LINE_MAX = 300
LEASE_MINUTES = "180"
ADMIT_COMMAND = "castline-admit"


class CplatError(Exception):
    """A `cplat` call failed: the first ERROR line (or a summary) and the exit code."""

    def __init__(self, message: str, returncode: int | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.returncode = returncode


def clone_path(settings: Settings, repo: str) -> Path:
    """Where the clone of `owner/name` lives: `<state>/clones/<owner>__<name>`."""
    return settings.clones / repo.replace("/", "__")


def call_env(
    settings: Settings, token: str, base: Mapping[str, str] | None = None
) -> dict[str, str]:
    """Environment of one `cplat` or git call: the inherited one plus control's credentials.

    git reads its credentials from `gh auth git-credential` (via GIT_CONFIG_*), so no token
    is written to a `.git/config`.
    """
    env = dict(os.environ if base is None else base)
    env["GH_TOKEN"] = token
    env["XDG_STATE_HOME"] = str(settings.xdg_state)
    env["TZ"] = "UTC"
    if settings.cplat_runs_repo:
        env["CPLAT_RUNS_REPO"] = settings.cplat_runs_repo
    env.pop("CLAUDE_CODE_OAUTH_TOKEN", None)
    env.pop("ANTHROPIC_API_KEY", None)
    mode = settings.auth_mode
    if mode == "subscription" and settings.claude_code_oauth_token:
        env["CLAUDE_CODE_OAUTH_TOKEN"] = settings.claude_code_oauth_token
    if mode == "api-key" and settings.anthropic_api_key:
        env["ANTHROPIC_API_KEY"] = settings.anthropic_api_key
    if settings.xdg_config_home:
        env["XDG_CONFIG_HOME"] = settings.xdg_config_home
    if settings.slack_webhook_url and (settings.castline_notify or "").strip().lower() == "slack":
        env["CPLAT_SLACK_WEBHOOK_CASTLINE"] = settings.slack_webhook_url  # channel "#castline"
    env["GIT_CONFIG_COUNT"] = "1"
    env["GIT_CONFIG_KEY_0"] = "credential.https://github.com.helper"
    env["GIT_CONFIG_VALUE_0"] = "!gh auth git-credential"
    env["GIT_TERMINAL_PROMPT"] = "0"
    return env


def error_line(result: Result) -> str:
    """The first `ERROR:` line without its prefix, else the first output line, else a summary."""
    for text in (result.stderr, result.stdout):
        for line in text.splitlines():
            if line.startswith("ERROR:"):
                return line.removeprefix("ERROR:").strip()
    for text in (result.stderr, result.stdout):
        for line in text.splitlines():
            if line.strip():
                return line.strip()
    return f"cplat exited {result.returncode}"


def last_line(result: Result) -> str:
    """The last line a command printed, stderr first: what it was doing when it was stopped, for
    example `GitHub rate limit (graphql): waiting until 11:16 UTC`."""
    for text in (result.stderr, result.stdout):
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        if lines:
            return lines[-1][:LAST_LINE_MAX]
    return ""


@dataclass(frozen=True)
class ClaimResult:
    """`dispatch claim` output: `raw` is the stdout, byte for byte."""

    raw: str
    document: dict[str, Any]

    @property
    def claim_id(self) -> str | None:
        claim = self.document.get("claim")
        if isinstance(claim, dict):
            return str(claim["claim_id"]) if "claim_id" in claim else None
        # the claim document itself carries the id (claim: null marks "no claim")
        if "claim" in self.document:
            return None
        value = self.document.get("claim_id")
        return str(value) if value is not None else None

    @property
    def reason(self) -> str:
        return str(self.document.get("reason") or "")


@dataclass(frozen=True)
class ReportResult:
    """`dispatch report-claim` mapped to the outcome the worker call answers."""

    outcome: str  # reported | already reported | stale | not_held | refused | running
    message: str = ""


class Cplat:
    def __init__(
        self, runner: Runner, settings: Settings, token_provider: Callable[[], str]
    ) -> None:
        self._runner = runner
        self._settings = settings
        self._token = token_provider

    @property
    def line_clone(self) -> Path:
        return clone_path(self._settings, self._settings.castline_line_repo or "")

    def _run(
        self,
        args: list[str],
        *,
        timeout: float,
        cwd: Path | None = None,
        detach: bool = False,
    ) -> Result:
        return self._runner.run(
            ["cplat", *args],
            timeout=timeout,
            env=call_env(self._settings, self._token()),
            cwd=cwd,
            detach_on_timeout=detach,
        )

    def _checked(
        self, args: list[str], *, timeout: float, cwd: Path | None = None, what: str
    ) -> Result:
        result = self._run(args, timeout=timeout, cwd=cwd)
        if result.returncode is None:
            message = f"the {what} did not finish within {timeout:g} s"
            last = last_line(result)
            raise CplatError(f"{message}; its last line: {last}" if last else message)
        if result.returncode != 0:
            raise CplatError(error_line(result), result.returncode)
        return result

    @staticmethod
    def _json(result: Result, what: str) -> dict[str, Any]:
        try:
            doc = json.loads(result.stdout)
        except ValueError as exc:
            raise CplatError(f"{what} printed no JSON", result.returncode) from exc
        if not isinstance(doc, dict):
            raise CplatError(f"{what} printed no JSON object", result.returncode)
        return doc

    def claim(self) -> ClaimResult:
        args = [
            "dispatch",
            "claim",
            "--lease",
            LEASE_MINUTES,
            "--admit",
            ADMIT_COMMAND,
            "--repo",
            str(self.line_clone),
        ]
        result = self._checked(args, timeout=CLAIM_TIMEOUT, what="claim command")
        return ClaimResult(result.stdout, self._json(result, "the claim command"))

    def report(self, path: Path) -> ReportResult:
        args = ["dispatch", "report-claim", str(path), "--repo", str(self.line_clone)]
        result = self._run(args, timeout=REPORT_TIMEOUT, detach=True)
        rc = result.returncode
        if rc is None:
            return ReportResult("running", "the report is still running; retry")
        if rc == 0:
            if any(line.startswith("already reported") for line in result.stdout.splitlines()):
                return ReportResult("already reported")
            return ReportResult("reported")
        if rc == 3:
            return ReportResult("stale")
        message = error_line(result)
        if rc == 1:
            if "unknown claim" in message or (
                "admission value of" in message and "does not match" in message
            ):
                return ReportResult("not_held", message)
            return ReportResult("refused", message)
        raise CplatError(message, rc)

    def status(self) -> dict[str, Any]:
        args = ["dispatch", "status", "--json", "--repo", str(self.line_clone)]
        result = self._checked(args, timeout=STATUS_TIMEOUT, what="status command")
        return self._json(result, "the status command")

    def needs(self) -> dict[str, Any]:
        result = self._checked(
            ["needs", "--json"], timeout=STATUS_TIMEOUT, cwd=self.line_clone, what="needs command"
        )
        return self._json(result, "the needs command")

    def pause_drain(self) -> None:
        self._checked(
            ["dispatch", "pause", "--drain", "--repo", str(self.line_clone)],
            timeout=SHORT_TIMEOUT,
            what="pause command",
        )

    def resume(self) -> None:
        self._checked(
            ["dispatch", "resume", "--repo", str(self.line_clone)],
            timeout=SHORT_TIMEOUT,
            what="resume command",
        )

    def answer(self, item: str, text: str) -> bool:
        """Deliver an answer; False when it still runs at the deadline (left running)."""
        args = ["dispatch", "answer", item, "--answer", text, "--repo", str(self.line_clone)]
        result = self._run(args, timeout=ANSWER_TIMEOUT, detach=True)
        if result.returncode is None:
            return False
        if result.returncode != 0:
            raise CplatError(error_line(result), result.returncode)
        return True

    def hold(self, item: str, reason: str) -> None:
        args = ["dispatch", "hold", item, "--reason", reason, "--repo", str(self.line_clone)]
        self._checked(args, timeout=HOLD_TIMEOUT, what="hold command")

    def release(self, item: str) -> None:
        """Clear the hold control raised on the item."""
        args = ["dispatch", "hold", item, "--clear", "--repo", str(self.line_clone)]
        self._checked(args, timeout=HOLD_TIMEOUT, what="hold command")

    def notify_once(self, system_clone: Path) -> None:
        args = ["notify", "--once", "--repo-dir", str(system_clone)]
        self._checked(args, timeout=NOTIFY_TIMEOUT, what="notify command")
