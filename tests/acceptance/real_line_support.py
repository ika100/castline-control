"""The GitHub side of the tests that run the REAL pinned `cplat` (AC-002.4): a fake `gh` on PATH, a bare local
`origin` behind the line repo's URL, a fake `claude` for the dispatcher's premise check and a `castline-admit`
stub that answers with the admission value control derives. Everything the dispatcher reaches is one of these
seams; nothing reaches GitHub, Claude or the network.

The shape of the fake `gh` and of the fake `claude` follows the test world of sdlc-foundry's own dispatcher
tests (tests/cplat/dispatch_world.py, dispatch_fake_gh.py). Nothing here imports castline_control at module level.
"""

# ruff: noqa: E501
from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest
import yaml
from acceptance_support import LINE

SRC = str(Path(__file__).resolve().parents[2] / "src")
TITLE = "Crash on start"
BODY = "It crashes.\nSteps: run it."

FAKE_GH = r"""#!%(py)s
import fcntl, json, os, re, subprocess, sys, time

PATH = os.environ["FAKE_GH_STATE"]
LOCK = open(PATH + ".lock", "a+")
fcntl.flock(LOCK, fcntl.LOCK_EX)
args = sys.argv[1:]
with open(PATH) as fh:
    S = json.load(fh)


def save():
    tmp = f"{PATH}.{os.getpid()}.tmp"
    with open(tmp, "w") as fh:
        json.dump(S, fh)
    os.replace(tmp, PATH)


S["log"].append({"argv": args})
save()


def opt(*names, multi=False, default=None):
    vals = []
    for i, a in enumerate(args):
        for n in names:
            if a == n and i + 1 < len(args):
                vals.append(args[i + 1])
            elif a.startswith(n + "=") and n.startswith("--"):
                vals.append(a.split("=", 1)[1])
    if multi:
        return [x for v in vals for x in v.split(",")]
    return vals[-1] if vals else default


def jq(expr, obj):
    if not re.fullmatch(r"\.[A-Za-z_][\w.]*", expr or ""):
        return json.dumps(obj)
    for part in expr.strip(".").split("."):
        obj = obj.get(part) if isinstance(obj, dict) else None
    if obj is None:
        return ""
    return obj if isinstance(obj, str) else json.dumps(obj)


def emit(obj):
    fields = opt("--json")
    if fields and isinstance(obj, dict):
        obj = {k: obj.get(k) for k in fields.split(",")}
    elif fields and isinstance(obj, list):
        obj = [{k: o.get(k) for k in fields.split(",")} for o in obj]
    expr = opt("--jq", "-q")
    print(jq(expr, obj) if expr else json.dumps(obj))


def issue_view(i):
    return {"number": i["number"], "title": i["title"], "body": i.get("body", ""), "state": i["state"],
            "labels": [{"name": n} for n in i["labels"]], "assignees": [{"login": a} for a in i.get("assignees", [])],
            "createdAt": i["createdAt"], "updatedAt": i.get("updatedAt") or i["createdAt"], "comments": i["comments"],
            "url": f"https://github.com/{S['slug']}/issues/{i['number']}", "stateReason": None,
            "closed": i["state"] == "CLOSED"}


def pr_view(p):
    return {"number": p["number"], "url": p["url"], "title": p.get("title", ""), "body": p.get("body", ""), "state": p["state"],
            "isDraft": p.get("isDraft", False), "headRefName": p["headRefName"], "baseRefName": "main", "headRefOid": p["head"],
            "mergeable": "MERGEABLE", "mergeCommit": None,
            "closingIssuesReferences": [{"number": n} for n in p.get("closes", [])],
            "labels": [], "statusCheckRollup": [], "reviewDecision": ""}


def body_text():
    b = opt("--body", "-b")
    f = opt("--body-file", "-F")
    if b is not None:
        return b
    if f:
        return sys.stdin.read() if f == "-" else open(f).read()
    return ""


cmd = args[:2]
if cmd == ["issue", "list"]:
    state = opt("--state", "-s", default="open")
    want = opt("--label", "-l", multi=True)
    rows = [i for i in S["issues"].values() if state == "all" or i["state"].lower() == state]
    rows = [i for i in rows if all(w in i["labels"] for w in want)]
    emit([issue_view(i) for i in sorted(rows, key=lambda i: i["number"])])
elif cmd == ["issue", "view"]:
    i = S["issues"].get(args[2].lstrip("#"))
    if not i:
        print("issue not found", file=sys.stderr)
        sys.exit(1)
    emit(issue_view(i))
elif cmd == ["issue", "edit"]:
    i = S["issues"][args[2].lstrip("#")]
    for n in opt("--add-label", multi=True):
        if n not in i["labels"]:
            i["labels"].append(n)
        if n not in S["labels"]:
            S["labels"].append(n)
    for n in opt("--remove-label", multi=True):
        if n in i["labels"]:
            i["labels"].remove(n)
    for a in opt("--add-assignee", multi=True):
        i.setdefault("assignees", []).append("me" if a == "@me" else a)
    for a in opt("--remove-assignee", multi=True):
        i["assignees"] = [x for x in i.get("assignees", []) if x != ("me" if a == "@me" else a)]
elif cmd == ["issue", "comment"]:
    i = S["issues"][args[2].lstrip("#")]
    i["comments"].append({"body": body_text(), "createdAt": time.strftime("%%Y-%%m-%%dT%%H:%%M:%%SZ", time.gmtime()), "author": {"login": "me"}})
elif cmd == ["issue", "close"]:
    S["issues"][args[2].lstrip("#")]["state"] = "CLOSED"
elif cmd == ["issue", "reopen"]:
    S["issues"][args[2].lstrip("#")]["state"] = "OPEN"
elif cmd == ["label", "create"]:
    if args[2] not in S["labels"]:
        S["labels"].append(args[2])
elif cmd == ["label", "list"]:
    emit([{"name": n} for n in S["labels"]])
elif cmd == ["pr", "list"]:
    state = opt("--state", "-s", default="open")
    head = opt("--head", "-H")
    rows = [p for p in S["prs"].values() if state == "all" or p["state"].lower() == state]
    rows = [p for p in rows if not head or p["headRefName"] == head]
    emit([pr_view(p) for p in sorted(rows, key=lambda p: p["number"])])
elif cmd == ["pr", "view"]:
    ref = str(args[2])
    p = next((p for p in S["prs"].values() if p["headRefName"] == ref or str(p["number"]) == ref.lstrip("#")), None)
    if not p:
        print("no pull requests found", file=sys.stderr)
        sys.exit(1)
    emit(pr_view(p))
elif cmd == ["repo", "view"]:
    owner, name = S["slug"].split("/")
    emit({"nameWithOwner": S["slug"], "name": name, "owner": {"login": owner}, "defaultBranchRef": {"name": "main"}})
elif args[:1] == ["api"]:
    path = args[1]
    if path == "user":
        emit({"login": "me"})
    else:
        m = re.search(r"/issues/(\d+)/events", path)
        if m:
            emit(S["issues"].get(m.group(1), {}).get("events", []))
        else:
            m = re.search(r"/issues/(\d+)/comments$", path)
            emit(S["issues"][m.group(1)]["comments"] if m else {})
elif args[:2] in (["run", "list"], ["secret", "list"]):
    print("[]")
elif args[:2] == ["auth", "git-credential"]:
    sys.stdin.read()
    tok = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if args[2:3] == ["get"] and tok:
        print(f"protocol=https\nhost=github.com\nusername=x-access-token\npassword={tok}")
save()
"""

FAKE_CLAUDE = r"""#!%(py)s
import json, sys
sys.stdin.read() if not sys.stdin.isatty() else None
answer = {"verdict": "holds", "evidence": "", "why": "still reproducible", "mode": "single"}
out = {"type": "result", "subtype": "success", "is_error": False, "result": json.dumps(answer), "session_id": "fake",
       "total_cost_usd": 0.01,
       "usage": {"input_tokens": 1000, "output_tokens": 500, "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0}}
print(json.dumps(out))
"""

ADMIT = r"""#!%(py)s
import json, pathlib, re, sys
sys.path.insert(0, %(src)r)
from castline_control import keys

req = json.load(sys.stdin)
with open(%(log)r, "a") as fh:
    fh.write(json.dumps(req) + "\n")
k = keys.derive(pathlib.Path(%(pem)r).read_text())
text = str(req.get("item_key") or req.get("item") or req.get("issue") or "")
m = re.search(r"(\d+)", text)
item = f"issue-{m.group(1)}" if m else text
print(json.dumps({"admit": True, "value": keys.admission_value(k, %(line)r, item),
                  "issue": {"title": %(title)r, "body": %(body)r}}))
"""


def _exe(path: Path, text: str) -> Path:
    path.write_text(text)
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path


def git(cwd: Path, *args: str, check: bool = True) -> str:
    done = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=False)
    if check and done.returncode:
        raise AssertionError(f"git {' '.join(args)}: {done.stderr}")
    return done.stdout.strip()


class RealLine:
    """The line repo `LINE` as the pinned dispatcher sees it: control's clone, a bare origin, `gh` and friends."""

    def __init__(
        self, tmp: Path, monkeypatch: pytest.MonkeyPatch, pem: str, state_dir: Path
    ) -> None:
        self.tmp = tmp
        self.bin = tmp / "line-bin"
        self.bin.mkdir()
        self.gh_file = tmp / "gh.json"
        self.bare = tmp / "origin.git"
        self.clone = state_dir / "clones" / LINE.replace("/", "__")
        self.admit_log = tmp / "admit.log"
        pem_file = tmp / "app.pem"
        pem_file.write_text(pem)
        self.gh_file.write_text(
            json.dumps(
                {
                    "slug": LINE,
                    "issues": {},
                    "prs": {},
                    "labels": [],
                    "log": [],
                }
            )
        )
        _exe(self.bin / "gh", FAKE_GH % {"py": sys.executable})
        _exe(self.bin / "claude", FAKE_CLAUDE % {"py": sys.executable})
        _exe(
            self.bin / "castline-admit",
            ADMIT
            % {
                "py": sys.executable,
                "src": SRC,
                "log": str(self.admit_log),
                "pem": str(pem_file),
                "line": LINE,
                "title": TITLE,
                "body": BODY,
            },
        )
        gitcfg = tmp / "gitconfig"
        gitcfg.write_text(
            "[user]\n\tname = t\n\temail = t@t\n[commit]\n\tgpgsign = false\n"
            "[init]\n\tdefaultBranch = main\n"
            f'[url "{self.bare}"]\n\tinsteadOf = https://github.com/{LINE}.git\n'
        )
        for key, value in {
            "PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}",
            "FAKE_GH_STATE": str(self.gh_file),
            "CPLAT_CLAUDE": str(self.bin / "claude"),
            "GIT_CONFIG_GLOBAL": str(gitcfg),
            "GIT_CONFIG_NOSYSTEM": "1",
        }.items():
            monkeypatch.setenv(key, value)
        subprocess.run(
            ["git", "init", "-q", "--bare", "-b", "main", str(self.bare)],
            check=True,
            env=os.environ,
        )
        self.clone.mkdir(parents=True)
        git(self.clone, "init", "-q", "-b", "main")
        git(self.clone, "remote", "add", "origin", f"https://github.com/{LINE}.git")
        (self.clone / "README.md").write_text("line\n")
        self.policy({"slots": 2, "budget": {"mode": "plan"}})
        self.issue(12)

    def policy(self, doc: dict[str, object]) -> None:
        """Write `.platform/dispatch.yml` on main (this is the owner's step, never control's)."""
        (self.clone / ".platform").mkdir(exist_ok=True)
        (self.clone / ".platform" / "dispatch.yml").write_text(yaml.safe_dump(doc))
        git(self.clone, "add", "-A")
        git(self.clone, "commit", "-qm", "policy")
        git(self.clone, "push", "-q", "-u", "origin", "main")
        git(self.clone, "fetch", "-q", "origin")

    def issue(self, number: int, labels: tuple[str, ...] = ("triaged", "bug")) -> None:
        doc = json.loads(self.gh_file.read_text())
        doc["issues"][str(number)] = {
            "number": number,
            "title": TITLE,
            "body": BODY,
            "state": "OPEN",
            "labels": list(labels),
            "assignees": [],
            "createdAt": f"2026-11-0{min(number, 9)}T08:00:00Z",
            "comments": [],
        }
        self.gh_file.write_text(json.dumps(doc))

    def push_branch(self, branch: str, *names: str) -> str:
        """Commits of `names` on `branch` of the bare origin (as a slot's checkpoint push); returns the head."""
        scratch = self.tmp / f"scratch-{branch.replace('/', '-')}"
        subprocess.run(
            ["git", "clone", "-q", str(self.bare), str(scratch)], check=True, env=os.environ
        )
        git(scratch, "checkout", "-q", "-b", branch, "origin/main")
        for name in names:
            (scratch / name).write_text(name + "\n")
            git(scratch, "add", name)
            git(scratch, "commit", "-qm", f"work: {name}")
        git(scratch, "push", "-q", "origin", f"HEAD:refs/heads/{branch}")
        return git(scratch, "rev-parse", "HEAD")
