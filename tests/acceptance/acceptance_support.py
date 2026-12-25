"""Fakes for the acceptance tests of spec 001: a fake `cplat` runner and a fake GitHub.

Only the design's seams are used: a Runner (canned `cplat` output) and an
`httpx.MockTransport` for GitHub. Nothing here imports castline_control at module level.
"""

# ruff: noqa: E501
from __future__ import annotations

import base64
import json
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, NamedTuple

import httpx

LINE = "ika100/line"
SYSTEM = "ika100/gitops"
STORE = "ika100/runs"
APP_ID = 4242
APP_ID_ENV = str(APP_ID)
WORKER_TOKEN = "worker-secret"  # noqa: S105
NOW = datetime(2026, 12, 24, 12, 0, 0, tzinfo=UTC)
WORKER = {"Authorization": f"Bearer {WORKER_TOKEN}"}
OWNER = {"Authorization": "Bearer admin-token"}
NON_ADMIN = {"Authorization": "Bearer user-token"}
UNIT_PERMISSIONS = {
    "contents": "write",
    "pull_requests": "write",
    "actions": "write",
    "checks": "read",
    "statuses": "read",
    "metadata": "read",
}


def iso(dt: datetime) -> str:
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


class Result(NamedTuple):
    returncode: int | None
    stdout: str
    stderr: str


def claim_doc(
    number: int = 12, n: int = 1, suffix: str = "5f2a9c1e", **extra: Any
) -> dict[str, Any]:
    return {
        "schema": 1,
        "claim_id": f"issue-{number}.{n}-{suffix}",
        "repo": LINE,
        "item": f"issue-{number}",
        "lease_expires_at": iso(NOW + timedelta(minutes=180)),
        **extra,
    }


class FakeDispatcher:
    """A Runner that answers like the pinned `cplat`, keeping the dispatcher's state."""

    def __init__(self) -> None:
        self.calls: list[list[str]] = []
        self.stdins: list[str | None] = []
        self.envs: list[Any] = []
        self.paused: dict[str, str] | None = None
        self.remote: list[dict[str, Any]] = []
        self.needs: list[dict[str, Any]] = []
        self.queue: list[str] = []
        self.limit_usd: float | None = 20.0
        self.used_usd = 3.2
        self.unknown_tokens: list[str] = []
        self.next_claims: list[dict[str, Any] | None] = []
        self.null_reason = "none ready"
        self.claim_returncode = 0
        self.report_results: list[tuple[int, str, str]] = []
        self.reported: list[dict[str, Any]] = []
        self.answers: list[list[str]] = []
        self.holds: list[tuple[str, str]] = []
        self.status_fails = False

    # ----- helpers for tests
    def build(self, number: int = 12, slot: int = 1, minutes_left: int = 120) -> dict[str, Any]:
        doc = claim_doc(number)
        self.remote.append(
            {
                "slot": slot,
                "claim_id": doc["claim_id"],
                "phase": "building",
                "repo": LINE,
                "item": f"issue-{number}",
                "claimed_at": "2026-12-24T10:00:00Z",
                "lease_expires_at": iso(NOW + timedelta(minutes=minutes_left)),
            }
        )
        return doc

    def need(
        self, kind: str, reason: str, number: int | None = 14, spec: str | None = None
    ) -> None:
        obj: dict[str, Any] = {"repo": LINE}
        if number is not None:
            obj["issue"] = number
        if spec is not None:
            obj["spec"] = spec
        self.needs.append(
            {
                "id": f"{kind}:{LINE}:{number}:abc",
                "kind": kind,
                "reason": reason,
                "since": "2026-12-24T09:00:00Z",
                "object": obj if kind != "budget" else {},
            }
        )

    def verbs(self) -> list[str]:
        """The cplat verb of each call, e.g. 'dispatch claim', 'needs', 'notify'."""
        out = []
        for args in self.calls:
            v = self._verb(args)
            if v:
                out.append(v)
        return out

    def calls_of(self, verb: str) -> list[list[str]]:
        return [a for a in self.calls if self._verb(a) == verb]

    @staticmethod
    def _verb(args: list[str]) -> str | None:
        if "dispatch" in args:
            i = args.index("dispatch")
            return "dispatch " + args[i + 1] if len(args) > i + 1 else "dispatch"
        for v in ("needs", "notify"):
            if v in args:
                return v
        return None

    # ----- Runner protocol
    def run(
        self,
        args: Any,
        *,
        timeout: float,
        env: Any = None,
        cwd: Path | None = None,
        stdin: str | None = None,
        detach_on_timeout: bool = False,
    ) -> Result:
        args = [str(a) for a in args]
        self.calls.append(args)
        self.stdins.append(stdin)
        self.envs.append(env)
        verb = self._verb(args)
        if verb == "dispatch claim":
            return self._claim()
        if verb == "dispatch report-claim":
            return self._report(args)
        if verb == "dispatch status":
            if self.status_fails:
                return Result(1, "", "ERROR: dispatch state unreadable\n")
            return Result(0, json.dumps(self._status()), "")
        if verb == "needs":
            return Result(0, json.dumps({"schema": 1, "items": self.needs}), "")
        if verb == "dispatch pause":
            self.paused = {"since": iso(NOW)}
            return Result(0, "paused\n", "")
        if verb == "dispatch resume":
            self.paused = None
            return Result(0, "resumed\n", "")
        if verb == "dispatch answer":
            self.answers.append(args)
            return Result(0, "answered\n", "")
        if verb == "dispatch hold":
            i = args.index("hold")
            reason = args[args.index("--reason") + 1]
            self.holds.append((args[i + 1], reason))
            return Result(0, "held\n", "")
        return Result(0, "", "")

    def _claim(self) -> Result:
        if self.claim_returncode:
            return Result(self.claim_returncode, "", "ERROR: premise check failed\n")
        nxt = self.next_claims.pop(0) if self.next_claims else None
        if nxt is None:
            return Result(
                0, json.dumps({"schema": 1, "claim": None, "reason": self.null_reason}), ""
            )
        self.remote.append(
            {
                "slot": len(self.remote) + 1,
                "claim_id": nxt["claim_id"],
                "phase": "building",
                "repo": nxt.get("repo", LINE),
                "item": nxt.get("item", "issue-12"),
                "claimed_at": "2026-12-24T10:00:00Z",
                "lease_expires_at": nxt["lease_expires_at"],
            }
        )
        # the claim document exactly as printed: deliberately odd spacing and key order
        return Result(0, json.dumps(nxt, indent=1, sort_keys=False), "")

    def _report(self, args: list[str]) -> Result:
        path = Path(args[args.index("report-claim") + 1])
        self.reported.append(json.loads(path.read_text()))
        rc, out, err = self.report_results.pop(0) if self.report_results else (0, "reported\n", "")
        return Result(rc, out, err)

    def _status(self) -> dict[str, Any]:
        return {
            "schema": 1,
            "repo": self.remote[0]["repo"] if self.remote else LINE,
            "paused": self.paused,
            "slots": {"total": 2, "remote": self.remote},
            "queue": self.queue,
            "cost": {"limit_usd": self.limit_usd, "used_usd": self.used_usd},
            "tokens": {"unknown": self.unknown_tokens},
        }


@dataclass
class FakeGitHub:
    """A tiny GitHub REST double behind httpx.MockTransport."""

    keys: Any = None
    requests: list[httpx.Request] = field(default_factory=list)
    unmatched: list[str] = field(default_factory=list)
    users: dict[str, tuple[str, bool]] = field(
        default_factory=lambda: {"admin-token": ("alice", True), "user-token": ("bob", False)}
    )
    roles: dict[str, str] = field(
        default_factory=lambda: {
            "writer": "write",
            "maint": "maintain",
            "boss": "admin",
            "reader": "read",
            "triager": "triage",
        }
    )
    issue: dict[str, Any] = field(
        default_factory=lambda: {"title": "Crash on start", "body": "It crashes.\nSteps: run it."}
    )
    labels: set[str] = field(default_factory=lambda: {"triaged"})
    triager: str = "writer"
    comments: list[dict[str, Any]] = field(default_factory=list)
    spec_status: dict[str, str] = field(default_factory=lambda: {"001-foo": "approved"})
    app_ok: bool = True
    installed: set[str] = field(default_factory=lambda: {LINE, STORE})
    store_private: bool = True
    install_contents: str = "write"
    protected: bool = True
    scanning: bool = True
    token_requests: list[dict[str, Any]] = field(default_factory=list)
    down: bool = False

    def client(self) -> httpx.Client:
        return httpx.Client(
            transport=httpx.MockTransport(self.handler), base_url="https://api.github.com"
        )

    # ----- convenience for tests
    def posted_comments(self) -> list[dict[str, Any]]:
        return [c for c in self.comments if c.get("_posted")]

    def add_comment(
        self, body: str, *, app_id: int | None = APP_ID, login: str = "castline[bot]"
    ) -> None:
        self.comments.append(
            {
                "id": 1000 + len(self.comments),
                "body": body,
                "user": {"login": login},
                "performed_via_github_app": {"id": app_id} if app_id is not None else None,
                "created_at": "2026-12-24T10:00:00Z",
            }
        )

    # ----- transport
    def handler(self, request: httpx.Request) -> httpx.Response:  # noqa: C901
        self.requests.append(request)
        if self.down:
            raise httpx.ConnectError("github is down", request=request)
        path = request.url.path
        method = request.method
        auth = request.headers.get("authorization", "")
        token = auth.split(" ", 1)[1] if " " in auth else ""

        def j(status: int, data: Any) -> httpx.Response:
            return httpx.Response(status, json=data)

        if method == "GET" and path == "/app":
            return (
                j(200, {"id": APP_ID, "slug": "castline"})
                if self.app_ok
                else j(401, {"message": "Bad"})
            )
        if method == "GET" and path == "/user":
            if token in self.users:
                return j(200, {"login": self.users[token][0]})
            return j(401, {"message": "Bad credentials"})
        if method == "GET" and path == f"/repos/{SYSTEM}":
            if token in self.users:
                login, admin = self.users[token]
                if admin:
                    return j(
                        200, {"full_name": SYSTEM, "permissions": {"admin": True, "push": True}}
                    )
                return j(200, {"full_name": SYSTEM, "permissions": {"admin": False, "pull": True}})
            return j(404, {"message": "Not Found"})
        m = re.fullmatch(r"/repos/([^/]+/[^/]+)/installation", path)
        if m and method == "GET":
            if m.group(1) in self.installed and self.app_ok:
                return j(200, {"id": 99, "permissions": {"contents": self.install_contents}})
            return j(404, {"message": "Not Found"})
        if method == "GET" and path == "/installation/repositories":
            repos = [{"full_name": r} for r in sorted(self.installed)]
            return j(200, {"total_count": len(repos), "repositories": repos})
        m = re.fullmatch(r"/app/installations/(\d+)/access_tokens", path)
        if m and method == "POST":
            body = json.loads(request.content or b"{}")
            self.token_requests.append(body)
            names = body.get("repositories", [])
            return j(
                201,
                {
                    "token": "ghs_unit_token_value",
                    "expires_at": iso(NOW + timedelta(hours=1)),
                    "permissions": body.get("permissions", {}),
                    "repositories": [{"full_name": f"{LINE.split('/')[0]}/{n}"} for n in names],
                },
            )
        if method == "GET" and path == f"/repos/{STORE}":
            return j(200, {"full_name": STORE, "private": self.store_private})
        if method == "GET" and path == f"/repos/{LINE}":
            status = "enabled" if self.scanning else "disabled"
            return j(
                200,
                {
                    "full_name": LINE,
                    "private": True,
                    "default_branch": "main",
                    "security_and_analysis": {
                        "secret_scanning": {"status": status},
                        "secret_scanning_push_protection": {"status": status},
                    },
                },
            )
        if method == "GET" and path == f"/repos/{LINE}/branches/main/protection":
            return (
                j(200, {"required_status_checks": {}})
                if self.protected
                else j(404, {"message": "Branch not protected"})
            )
        m = re.fullmatch(rf"/repos/{LINE}/contents/docs/specs/([^/]+)/spec\.md", path)
        if m and method == "GET":
            spec = m.group(1)
            if spec not in self.spec_status:
                return j(404, {"message": "Not Found"})
            text = f"---\nspec_id: {spec}\nstatus: {self.spec_status[spec]}\n---\n# spec\n"
            if "raw" in request.headers.get("accept", ""):
                return httpx.Response(200, text=text)
            return j(
                200, {"encoding": "base64", "content": base64.b64encode(text.encode()).decode()}
            )
        m = re.fullmatch(rf"/repos/{LINE}/issues/(\d+)", path)
        if m and method == "GET":
            return j(
                200,
                {
                    "number": int(m.group(1)),
                    "state": "open",
                    "title": self.issue["title"],
                    "body": self.issue["body"],
                    "labels": [{"name": n} for n in sorted(self.labels)],
                },
            )
        if method == "GET" and path == f"/repos/{LINE}/issues":
            return j(
                200,
                [
                    {
                        "number": 12,
                        "state": "open",
                        "title": self.issue["title"],
                        "body": self.issue["body"],
                        "labels": [{"name": n} for n in sorted(self.labels)],
                    }
                ]
                if "castline-frozen" in self.labels
                else [],
            )
        m = re.fullmatch(rf"/repos/{LINE}/issues/(\d+)/events", path)
        if m and method == "GET":
            return j(
                200,
                [
                    {
                        "event": "labeled",
                        "label": {"name": "triaged"},
                        "actor": {"login": self.triager},
                        "created_at": "2026-12-24T09:00:00Z",
                    }
                ],
            )
        m = re.fullmatch(rf"/repos/{LINE}/issues/(\d+)/comments", path)
        if m and method == "GET":
            return j(200, [{k: v for k, v in c.items() if k != "_posted"} for c in self.comments])
        if m and method == "POST":
            body = json.loads(request.content)["body"]
            self.add_comment(body)
            self.comments[-1]["created_at"] = iso(NOW)
            self.comments[-1]["_posted"] = True
            return j(201, {"id": self.comments[-1]["id"]})
        m = re.fullmatch(rf"/repos/{LINE}/issues/(\d+)/labels", path)
        if m and method in ("POST", "PUT"):
            self.labels |= set(json.loads(request.content).get("labels", []))
            return j(200, [{"name": n} for n in sorted(self.labels)])
        m = re.fullmatch(rf"/repos/{LINE}/collaborators/([^/]+)/permission", path)
        if m and method == "GET":
            role = self.roles.get(m.group(1))
            if role is None:
                return j(404, {"message": "Not a collaborator"})
            return j(200, {"permission": role, "role_name": role})
        self.unmatched.append(f"{method} {path}")
        return j(404, {"message": "Not Found"})


def issue_request(number: int = 12) -> dict[str, Any]:
    """The admission request of spec 265 for an issue (extra keys cover naming variants)."""
    return {
        "kind": "fix",
        "repo": LINE,
        "item": f"issue-{number}",
        "issue": number,
        "number": number,
        "item_key": f"issue-{number}",
    }


def spec_request(spec: str = "001-foo") -> dict[str, Any]:
    return {
        "kind": "ship",
        "repo": LINE,
        "item": f"spec-{spec.split('-')[0]}",
        "spec": spec,
        "item_key": f"spec-{spec.split('-')[0]}",
    }
