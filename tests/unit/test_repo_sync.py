"""RepoSync: clone paths, system repo discovery, fast-forward and re-clone."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from castline_control.cplat import CplatError
from castline_control.repo_sync import RepoSync, system_repo_of
from castline_control.runner import Result
from castline_control.settings import Settings


class GitFake:
    """Answers git calls; a clone creates `<dest>/.git` and optionally a `.platform-app.yml`."""

    def __init__(self, app_yml: str | None = None) -> None:
        self.calls: list[tuple[list[str], Path | None]] = []
        self.fail: dict[str, Result] = {}
        self.app_yml = app_yml
        self.envs: list[Any] = []

    def run(self, args: Any, *, timeout: float, env: Any = None, cwd: Path | None = None, **_: Any):
        args = list(args)
        self.calls.append((args, cwd))
        self.envs.append(env)
        verb = args[1]
        if verb in self.fail:
            return self.fail[verb]
        if verb == "clone":
            dest = Path(args[3])
            (dest / ".git").mkdir(parents=True)
            if self.app_yml and dest.name.startswith("acme__line"):
                (dest / ".platform-app.yml").write_text(self.app_yml)
        if verb == "symbolic-ref":
            return Result(0, "origin/main\n", "")
        return Result(0, "", "")

    def verbs(self) -> list[str]:
        return [a[1] for a, _ in self.calls]


def sync(tmp_path: Path, git: GitFake) -> RepoSync:
    s = Settings(castline_line_repo="acme/line", castline_state_dir=tmp_path, _env_file=None)
    return RepoSync(git, s, lambda: "tok")


APP = "name: line\ngitops_apps:\n  - acme/sys\n  - acme/other\n"


def test_ensure_clones_line_and_system_repo(tmp_path):
    git = GitFake(APP)
    rs = sync(tmp_path, git)
    rs.ensure()
    assert rs.line_clone == tmp_path / "clones" / "acme__line"
    assert (tmp_path / "clones" / "acme__line" / ".git").is_dir()
    assert rs.system_clone == tmp_path / "clones" / "acme__sys"
    urls = [a[2] for a, _ in git.calls if a[1] == "clone"]
    assert urls == ["https://github.com/acme/line.git", "https://github.com/acme/sys.git"]
    assert git.envs[0]["GH_TOKEN"] == "tok"


def test_ensure_without_app_file_has_no_system_clone(tmp_path):
    git = GitFake()
    rs = sync(tmp_path, git)
    rs.ensure()
    assert rs.system_clone is None
    assert git.verbs() == ["clone"]


def test_ensure_is_idempotent(tmp_path):
    git = GitFake()
    rs = sync(tmp_path, git)
    rs.ensure()
    rs.ensure()
    assert git.verbs() == ["clone"]


def test_refresh_fetches_and_fast_forwards(tmp_path):
    git = GitFake()
    rs = sync(tmp_path, git)
    rs.ensure()
    git.calls.clear()
    rs.refresh()
    assert [a for a, _ in git.calls] == [
        ["git", "fetch", "origin"],
        ["git", "symbolic-ref", "--short", "refs/remotes/origin/HEAD"],
        ["git", "merge", "--ff-only", "origin/main"],
    ]
    assert all(cwd == rs.line_clone for _, cwd in git.calls)


def test_refresh_reclones_when_fast_forward_fails(tmp_path):
    git = GitFake()
    rs = sync(tmp_path, git)
    rs.ensure()
    marker = rs.line_clone / "stale"
    marker.write_text("x")
    git.fail["merge"] = Result(128, "", "fatal: Not possible to fast-forward")
    rs.refresh()
    assert git.verbs()[-1] == "clone"
    assert not marker.exists()
    assert (rs.line_clone / ".git").is_dir()


def test_refresh_keeps_clone_when_fetch_fails(tmp_path):
    git = GitFake()
    rs = sync(tmp_path, git)
    rs.ensure()
    git.fail["fetch"] = Result(128, "", "fatal: unable to access\n")
    with pytest.raises(CplatError, match="unable to access"):
        rs.refresh()
    assert (rs.line_clone / ".git").is_dir()
    assert git.verbs().count("clone") == 1


def test_refresh_clones_a_missing_clone(tmp_path):
    git = GitFake()
    sync(tmp_path, git).refresh()
    assert git.verbs() == ["clone"]


def test_failed_clone_leaves_nothing(tmp_path):
    git = GitFake()
    git.fail["clone"] = Result(128, "", "fatal: repository not found\n")
    rs = sync(tmp_path, git)
    with pytest.raises(CplatError, match="repository not found"):
        rs.ensure()
    assert not rs.line_clone.exists()


def test_unset_line_repo_raises(tmp_path):
    rs = RepoSync(GitFake(), Settings(castline_state_dir=tmp_path, _env_file=None), lambda: "t")
    with pytest.raises(CplatError):
        rs.ensure()
    with pytest.raises(CplatError):
        rs.refresh()


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("gitops_apps:\n  - acme/sys\n", "acme/sys"),
        ("gitops_apps:\n  - repo: acme/sys\n    x: 1\n", "acme/sys"),
        ("gitops_apps:\n  - 'acme/sys'\n", "acme/sys"),
        ("gitops_apps:\n  # none\n", None),
        ("gitops_apps:\nother: 1\n", None),
        ("name: x\n", None),
        ("gitops_apps:\n  - not a repo\n", None),
    ],
)
def test_system_repo_of(tmp_path, text, expected):
    f = tmp_path / ".platform-app.yml"
    f.write_text(text)
    assert system_repo_of(f) == expected


def test_system_repo_of_missing_file(tmp_path):
    assert system_repo_of(tmp_path / "nope.yml") is None
