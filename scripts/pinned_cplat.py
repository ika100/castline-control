"""Resolve the `cplat` of the sdlc-foundry release the Dockerfile pins, for tests (ADR-002)."""

from __future__ import annotations

import os
import re
import shutil
import subprocess  # nosec B404
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

SOURCE = "https://github.com/ika100/sdlc-foundry"
IMAGE_CPLAT = Path("/usr/local/bin/cplat")
SCRIPT = Path("scripts/cplat/cplat.py")


@dataclass(frozen=True)
class PinnedCplat:
    ref: str
    platform: Path
    bin_dir: Path


def pinned_ref(dockerfile: Path) -> str:
    """The value of `ARG SDLC_FOUNDRY_REF`; ValueError when the Dockerfile has none."""
    match = re.search(r"^ARG SDLC_FOUNDRY_REF=(\S+)$", dockerfile.read_text(), re.M)
    if match is None:
        raise ValueError(f"{dockerfile} has no ARG SDLC_FOUNDRY_REF=<ref>")
    return match.group(1)


def _write_wrapper(path: Path, script: Path) -> None:
    """Put the wrapper in place in one step, so a second test process never runs half a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=path.parent, prefix="cplat-")
    with os.fdopen(fd, "w") as out:
        out.write(f'#!/bin/sh\nexec "{sys.executable}" "{script}" "$@"\n')
    work = Path(name)
    work.chmod(0o755)
    work.replace(path)


def _clone(ref: str, target: Path, source: str) -> None:
    """A shallow clone next to the target, then a rename, so a half clone is never used."""
    target.parent.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(dir=target.parent, prefix="clone-"))
    try:
        cmd = ["git", "clone", "--quiet", "--depth", "1", "--branch", ref, source, str(work / "c")]
        done = subprocess.run(  # noqa: S603  # nosec B603
            cmd, capture_output=True, text=True, check=False
        )
        if done.returncode != 0:
            raise RuntimeError(f"cannot fetch sdlc-foundry {ref}: {done.stderr.strip()}")
        try:
            (work / "c").rename(target)
        except OSError:
            if not (target / SCRIPT).is_file():  # else another process was faster
                raise
    finally:
        shutil.rmtree(work, ignore_errors=True)


def ensure(repo_root: Path, cache: Path | None = None, source: str = SOURCE) -> PinnedCplat:
    """The image's own `cplat`, else a cached clone at the pinned ref.

    RuntimeError when the fetch fails.
    """
    ref = pinned_ref(repo_root / "Dockerfile")
    platform = os.environ.get("CPLAT_PLATFORM")
    if cache is None and platform and IMAGE_CPLAT.is_file():
        return PinnedCplat(ref, Path(platform), IMAGE_CPLAT.parent)
    if cache is None:
        cache = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
    base = cache / "castline-control" / "sdlc-foundry"
    checkout = base / ref
    if not (checkout / SCRIPT).is_file():
        _clone(ref, checkout, source)
    # one wrapper per interpreter: two worktrees have a venv each
    key = re.sub(r"[^A-Za-z0-9]+", "-", sys.executable).strip("-")
    bin_dir = base / "bin" / ref / key
    _write_wrapper(bin_dir / "cplat", checkout / SCRIPT)
    return PinnedCplat(ref, checkout, bin_dir)
