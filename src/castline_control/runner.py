"""The one place control starts subprocesses: a `Runner` protocol and its real implementation."""

from __future__ import annotations

import subprocess  # nosec B404 - the one place control starts processes, argv lists only
import threading
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import NamedTuple, Protocol


class Result(NamedTuple):
    """Outcome of one subprocess; `returncode` is None while it still runs at the deadline."""

    returncode: int | None
    stdout: str
    stderr: str


class Runner(Protocol):
    def run(
        self,
        args: Sequence[str],
        *,
        timeout: float,
        env: Mapping[str, str] | None = None,
        cwd: Path | None = None,
        stdin: str | None = None,
        detach_on_timeout: bool = False,
    ) -> Result: ...


class SubprocessRunner:
    """Runs argument lists (never a shell) with a deadline."""

    def run(
        self,
        args: Sequence[str],
        *,
        timeout: float,
        env: Mapping[str, str] | None = None,
        cwd: Path | None = None,
        stdin: str | None = None,
        detach_on_timeout: bool = False,
    ) -> Result:
        try:
            proc = subprocess.Popen(  # noqa: S603  # nosec B603 - argv list, no shell
                list(args),
                stdin=subprocess.PIPE if stdin is not None else subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                env=dict(env) if env is not None else None,
                cwd=cwd,
                text=True,
            )
        except OSError as exc:
            return Result(127, "", f"ERROR: cannot start {args[0]}: {exc.strerror or exc}\n")
        try:
            out, err = proc.communicate(stdin, timeout=timeout)
        except subprocess.TimeoutExpired:
            if detach_on_timeout:
                threading.Thread(target=_reap, args=(proc,), daemon=True).start()
                return Result(None, "", "")
            proc.kill()
            out, err = proc.communicate()
            return Result(None, out or "", err or "")
        return Result(proc.returncode, out or "", err or "")


def _reap(proc: subprocess.Popen[str]) -> None:
    """Wait for a detached process so it leaves no zombie, and drain its pipes."""
    try:
        proc.communicate()
    except Exception:  # noqa: BLE001  # nothing to do for a detached process
        proc.kill()
        proc.wait()
