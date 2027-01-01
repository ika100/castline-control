"""The admission decision: approve owner-caused items, freeze issue text, hold edited issues."""

from __future__ import annotations

import base64
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from castline_control import freeze, items, keys
from castline_control.cplat import Cplat
from castline_control.github_app import GitHubApp, GitHubUnavailable
from castline_control.keys import Keys

FROZEN_LABEL = "castline-frozen"
TRIAGED_LABEL = "triaged"
WRITER_ROLES = frozenset({"admin", "maintain", "write"})
APPROVED_STATES = frozenset({"approved", "building"})
HOLD_REASON = items.HOLD_REASON
ANSWERS_HEAD = (
    "Answers of the owner to earlier questions about this issue, recorded by Castline. "
    "They are part of the task and win over the issue's text below."
)
HELD_QUESTION = (
    "The issue was edited after triage. Should it be built from the text as it was at triage "
    "(below), or what should change?"
)
GONE_REASON = (
    "the freeze comment of #{number} is gone or invalid; "
    "remove castline-frozen and apply triaged again to re-freeze"
)


@dataclass(frozen=True)
class Verdict:
    admit: bool
    value: str | None = None
    issue: dict[str, str] | None = None
    reason: str | None = None


def _decline(reason: str) -> Verdict:
    return Verdict(admit=False, reason=reason)


def _time(value: str | None) -> datetime:
    if not value:
        return datetime.min.replace(tzinfo=UTC)
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


class _Github:
    """The GitHub calls of one admission, authenticated with control's installation token."""

    def __init__(self, gh: GitHubApp, repo: str) -> None:
        self.gh = gh
        self.repo = repo
        self.app_id = str(getattr(gh, "_app_id", ""))

    def get(self, path: str, **params: Any) -> Any:
        response = self.gh.api("GET", path, token=self.gh.control_token(), params=params or None)
        if response.status_code == 404:
            return None
        if response.status_code != 200:
            raise GitHubUnavailable(f"GitHub answered {response.status_code} for GET {path}")
        return response.json()

    def pages(self, path: str, **params: Any) -> list[Any]:
        items: list[Any] = []
        page = 1
        while True:
            batch = self.get(path, per_page=100, page=page, **params)
            if batch is None:
                raise GitHubUnavailable(f"GitHub answered 404 for GET {path}")
            items.extend(batch)
            if len(batch) < 100:
                return items
            page += 1

    def post(self, path: str, payload: dict[str, Any]) -> None:
        response = self.gh.api("POST", path, token=self.gh.control_token(), json=payload)
        if response.status_code not in (200, 201):
            raise GitHubUnavailable(f"GitHub answered {response.status_code} for POST {path}")

    def authored_by_app(self, comment: dict[str, Any]) -> bool:
        via = comment.get("performed_via_github_app")
        return isinstance(via, dict) and str(via.get("id")) == self.app_id != ""


def _default_branch(gh: _Github) -> str:
    data = gh.get(f"/repos/{gh.repo}") or {}
    return str(data.get("default_branch") or "main")


def _spec_status(text: str) -> str | None:
    front = re.match(r"---\s*\n(.*?)\n---", text, re.DOTALL)
    if not front:
        return None
    match = re.search(r"^status:\s*([\w-]+)", front.group(1), re.MULTILINE)
    return match.group(1) if match else None


def _decide_spec(request: dict[str, Any], gh: _Github, keyset: Keys) -> Verdict:
    spec = str(request.get("spec") or "")
    item_key = str(request.get("item_key") or f"spec-{spec.split('-')[0]}")
    declined = _decline(f"spec {spec} is not approved on main")
    if not re.fullmatch(r"[\w.-]+", spec):
        return declined
    data = gh.get(f"/repos/{gh.repo}/contents/docs/specs/{spec}/spec.md", ref=_default_branch(gh))
    if not isinstance(data, dict) or data.get("encoding") != "base64":
        return declined
    try:
        text = base64.b64decode(data["content"]).decode()
    except (KeyError, ValueError):
        return declined
    if _spec_status(text) not in APPROVED_STATES:
        return declined
    return Verdict(admit=True, value=keys.admission_value(keyset, gh.repo, item_key))


def _issue_number(request: dict[str, Any]) -> int | None:
    for field in ("issue", "number", "item_key", "item"):
        raw = request.get(field)
        if isinstance(raw, int) and not isinstance(raw, bool):
            return raw
        match = re.fullmatch(r"(?:issue-)?#?(\d+)", str(raw or ""))
        if match:
            return int(match.group(1))
    return None


def _triaged_by_writer(gh: _Github, number: int) -> tuple[bool, str | None]:
    """(a writer applied the newest `triaged` label, when it was applied)."""
    events = gh.pages(f"/repos/{gh.repo}/issues/{number}/events")
    labeled = [
        e
        for e in events
        if e.get("event") == "labeled" and (e.get("label") or {}).get("name") == TRIAGED_LABEL
    ]
    if not labeled:
        return False, None
    newest = max(labeled, key=lambda e: _time(e.get("created_at")))
    actor = newest.get("actor") or {}
    login = actor.get("login")
    when = newest.get("created_at")
    if not login or actor.get("type") == "Bot" or str(login).endswith("[bot]"):
        return False, when
    permission = gh.get(f"/repos/{gh.repo}/collaborators/{login}/permission")
    role = (permission or {}).get("role_name")
    return role in WRITER_ROLES, when


def _valid_freeze(
    gh: _Github, keyset: Keys, number: int, comments: list[Any], since: str | None
) -> freeze.Frozen | None:
    """The newest freeze comment written by control's App, verified, and newer than `since`."""
    best: tuple[datetime, freeze.Frozen] | None = None
    for comment in comments:
        if not gh.authored_by_app(comment):
            continue
        frozen = freeze.parse_freeze(keyset, comment.get("body") or "")
        if frozen is None or frozen.repo != gh.repo or frozen.issue != number:
            continue
        created = _time(comment.get("created_at"))
        if since is not None and created < _time(since):
            continue
        if best is None or created >= best[0]:
            best = (created, frozen)
    return best[1] if best else None


def _edited(
    gh: _Github, cplat: Cplat, keyset: Keys, number: int, comments: list[Any], live_sha: str
) -> bool:
    """Hold the item unless a valid held marker already names this live text; True if held now."""
    for comment in comments:
        if gh.authored_by_app(comment) and (
            freeze.parse_held(keyset, comment.get("body") or "", repo=gh.repo, number=number)
            == live_sha
        ):
            return False
    cplat.hold(f"issue-{number}", HOLD_REASON)
    gh.post(
        f"/repos/{gh.repo}/issues/{number}/comments",
        {"body": freeze.held_marker(keyset, gh.repo, number, live_sha)},
    )
    return True


def _answers(
    gh: _Github, keyset: Keys, number: int, comments: list[Any], since: str | None
) -> list[freeze.Answer]:
    """The owner's recorded answers since the triage, oldest first, each once."""
    found: list[tuple[datetime, freeze.Answer]] = []
    for comment in comments:
        created = _time(comment.get("created_at"))
        if not gh.authored_by_app(comment) or created < _time(since):
            continue
        answer = freeze.parse_answer(keyset, comment.get("body") or "", repo=gh.repo, number=number)
        if answer is not None:
            found.append((created, answer))
    return list(dict.fromkeys(a for _, a in sorted(found, key=lambda pair: pair[0])))


def _frozen_issue(frozen: freeze.Frozen, answers: list[freeze.Answer]) -> dict[str, str]:
    """The frozen text, after the answers: the dispatcher hands a worker the issue's text only (it
    takes an answer along only for a spec) and cuts the end of a long one."""
    if not answers:
        return {"title": frozen.title, "body": frozen.body}
    parts = [ANSWERS_HEAD]
    parts += [
        f"Question: {a.question}\nAnswer: {a.text}" if a.question else f"Answer: {a.text}"
        for a in answers
    ]
    return {
        "title": frozen.title,
        "body": "\n\n".join([*parts, "The issue's text:", frozen.body]),
    }


def record_answer(
    repo: str, number: int, question: str, text: str, gh: GitHubApp, keys: Keys
) -> None:
    """Keep an answer of the owner on the issue, signed, for the next claim of the item."""
    _Github(gh, repo).post(
        f"/repos/{repo}/issues/{number}/comments",
        {"body": freeze.answer_comment(keys, repo, number, question, text)},
    )


def frozen_text_gone(repo: str, number: int, gh: GitHubApp, keys: Keys) -> str | None:
    """Why no answer can release the held issue: nothing is left to build from until it is triaged
    again. None when its frozen text is there."""
    api = _Github(gh, repo)
    _, triaged_at = _triaged_by_writer(api, number)
    comments = api.pages(f"/repos/{repo}/issues/{number}/comments")
    if _valid_freeze(api, keys, number, comments, triaged_at) is None:
        return GONE_REASON.format(number=number)
    return None


def _label_names(issue: dict[str, Any]) -> set[str]:
    return {str(x.get("name")) for x in issue.get("labels") or []}


def _decide_issue(request: dict[str, Any], gh: _Github, cplat: Cplat, keyset: Keys) -> Verdict:
    number = _issue_number(request)
    if number is None:
        return _decline("the admission request names no issue")
    writer, triaged_at = _triaged_by_writer(gh, number)
    if not writer:
        return _decline(f"triage label on #{number} was not applied by a writer")
    issue = gh.get(f"/repos/{gh.repo}/issues/{number}")
    if not isinstance(issue, dict):
        return _decline(f"issue #{number} does not exist")
    title = str(issue.get("title") or "")
    body = str(issue.get("body") or "")
    live_sha = freeze.issue_sha256(title, body)
    comments = gh.pages(f"/repos/{gh.repo}/issues/{number}/comments")
    frozen = _valid_freeze(gh, keyset, number, comments, triaged_at)
    value = keys.admission_value(keyset, gh.repo, f"issue-{number}")
    labelled = FROZEN_LABEL in _label_names(issue)

    if frozen is None and not labelled:
        try:
            text = freeze.freeze_comment(keyset, gh.repo, number, title, body)
        except freeze.FreezeTooLong as exc:
            return _decline(str(exc))
        gh.post(f"/repos/{gh.repo}/issues/{number}/comments", {"body": text})
        gh.post(f"/repos/{gh.repo}/issues/{number}/labels", {"labels": [FROZEN_LABEL]})
        return Verdict(admit=True, value=value, issue={"title": title, "body": body})
    if frozen is None:
        _edited(gh, cplat, keyset, number, comments, live_sha)
        return _decline(GONE_REASON.format(number=number))
    answers = _answers(gh, keyset, number, comments, triaged_at)
    if frozen.sha256 != live_sha:
        _edited(gh, cplat, keyset, number, comments, live_sha)
    elif not labelled:
        gh.post(f"/repos/{gh.repo}/issues/{number}/labels", {"labels": [FROZEN_LABEL]})
    return Verdict(admit=True, value=value, issue=_frozen_issue(frozen, answers))


def decide(request: dict[str, Any], gh: GitHubApp, cplat: Cplat, keys: Keys) -> Verdict:
    """The admission answer for one request; GitHub trouble raises GitHubUnavailable."""
    repo = str(request.get("repo") or "")
    api = _Github(gh, repo)
    if request.get("kind") == "ship":
        return _decide_spec(request, api, keys)
    if request.get("kind") == "fix":
        return _decide_issue(request, api, cplat, keys)
    return _decline(f"unknown item kind {request.get('kind')!r}")


def _hold_if_edited(api: _Github, cplat: Cplat, keys: Keys, issue: dict[str, Any]) -> bool:
    """Hold a frozen issue whose live text differs from the frozen one; True if held now."""
    number = int(issue["number"])
    comments = api.pages(f"/repos/{api.repo}/issues/{number}/comments")
    frozen = _valid_freeze(api, keys, number, comments, None)
    live_sha = freeze.issue_sha256(str(issue.get("title") or ""), str(issue.get("body") or ""))
    if frozen is not None and frozen.sha256 == live_sha:
        return False
    return _edited(api, cplat, keys, number, comments, live_sha)


def sweep(repo: str, gh: GitHubApp, cplat: Cplat, keys: Keys) -> list[int]:
    """Hold every open issue labelled castline-frozen whose text changed; the ones held now."""
    api = _Github(gh, repo)
    return [
        int(issue["number"])
        for issue in api.pages(f"/repos/{repo}/issues", labels=FROZEN_LABEL, state="open")
        if "pull_request" not in issue and _hold_if_edited(api, cplat, keys, issue)
    ]


def landing_hold(repo: str, number: int, gh: GitHubApp, cplat: Cplat, keys: Keys) -> str | None:
    """Why the finished change of an issue may not be merged now: the item's hold, after a last
    look at the issue's text (the sweep may not have seen the latest edit yet)."""
    api = _Github(gh, repo)
    issue = api.get(f"/repos/{repo}/issues/{number}")
    if isinstance(issue, dict) and FROZEN_LABEL in _label_names(issue):
        _hold_if_edited(api, cplat, keys, issue)
    return items.hold_reason(items.Item(repo, "issue", number=number), cplat.needs())


def release_closed(repo: str, gh: GitHubApp, cplat: Cplat) -> list[int]:
    """Clear control's own holds on issues that are closed: nothing is left to decide there."""
    api = _Github(gh, repo)
    released: list[int] = []
    for need in items.need_items(cplat.needs()):
        item = items.from_object(need.get("object") or {})
        if need.get("kind") != "hold" or need.get("reason") != HOLD_REASON:
            continue
        if item is None or item.repo != repo or item.number is None:
            continue
        issue = api.get(f"/repos/{repo}/issues/{item.number}")
        if isinstance(issue, dict) and issue.get("state") == "closed":
            cplat.release(item.key)
            released.append(item.number)
    return released
