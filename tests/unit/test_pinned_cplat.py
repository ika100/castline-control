from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from scripts import pinned_cplat as pc

ROOT = Path(__file__).resolve().parents[2]


def _git(cwd: Path, *args: str) -> None:
    ident = ["-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false"]
    subprocess.run(["git", *ident, *args], cwd=cwd, check=True, capture_output=True)


@pytest.fixture
def source(tmp_path: Path) -> Path:
    repo = tmp_path / "source"
    (repo / pc.SCRIPT).parent.mkdir(parents=True)
    (repo / pc.SCRIPT).write_text("import sys\nprint('fake', *sys.argv[1:])\n")
    _git(repo, "init", "-q")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "one")
    _git(repo, "tag", "v9.9.9")
    return repo


@pytest.fixture
def root(tmp_path: Path) -> Path:
    (tmp_path / "Dockerfile").write_text("FROM x\nARG SDLC_FOUNDRY_REF=v9.9.9\n")
    return tmp_path


def test_the_ref_comes_from_the_dockerfile(tmp_path: Path) -> None:
    assert pc.pinned_ref(ROOT / "Dockerfile") == "v6.3.0"
    (tmp_path / "Dockerfile").write_text("FROM x\n")
    with pytest.raises(ValueError, match="SDLC_FOUNDRY_REF"):
        pc.pinned_ref(tmp_path / "Dockerfile")


def test_ensure_clones_once_and_runs_it(root: Path, source: Path, tmp_path: Path) -> None:
    first = pc.ensure(root, tmp_path / "cache", source.as_uri())
    assert first.ref == "v9.9.9"
    out = subprocess.run([first.bin_dir / "cplat", "a b"], capture_output=True, text=True)
    assert out.stdout == "fake a b\n"
    again = pc.ensure(root, tmp_path / "cache", "file:///nowhere")  # cached: no fetch
    assert again == first
    assert sorted(p.name for p in first.platform.parent.iterdir()) == ["bin", "v9.9.9"]


def test_a_failed_fetch_names_the_ref(root: Path, tmp_path: Path) -> None:
    with pytest.raises(RuntimeError, match=r"v9\.9\.9"):
        pc.ensure(root, tmp_path / "cache", (tmp_path / "missing").as_uri())
    assert list((tmp_path / "cache" / "castline-control" / "sdlc-foundry").iterdir()) == []


def test_the_fixture_runs_the_real_release(pinned_cplat: pc.PinnedCplat) -> None:
    assert os.environ["CPLAT_PLATFORM"] == str(pinned_cplat.platform)
    out = subprocess.run(["cplat", "dispatch", "claim", "--help"], capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    assert "--admit" in out.stdout
