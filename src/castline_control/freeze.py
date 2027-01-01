"""Signed freeze and held-marker comments: the issue text control froze at triage."""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from castline_control.keys import Keys

MAX_COMMENT = 65536
FREEZE_TEXT = (
    "Castline froze this issue's text at triage. Workers build from this text only; "
    "later edits hold the item."
)
ANSWER_TEXT = (
    "Castline recorded the owner's answer. The next worker gets it together with the frozen text."
)
HELD_TEXT = "Castline held this item: the issue was edited after triage."
_FREEZE = re.compile(r"<!-- castline-freeze (\{[^\n]*\}) -->")
_HELD = re.compile(r"<!-- castline-held (\{[^\n]*\}) -->")
_ANSWER = re.compile(r"<!-- castline-answer (\{[^\n]*\}) -->")
_SHA = re.compile(r"[0-9a-f]{64}")


class FreezeTooLong(ValueError):  # noqa: N818 - reads as the decline reason
    """The freeze comment would exceed GitHub's comment size limit."""


@dataclass(frozen=True)
class Frozen:
    repo: str
    issue: int
    title: str
    body: str
    sha256: str
    frozen_at: str


@dataclass(frozen=True)
class Answer:
    question: str
    text: str


def issue_sha256(title: str, body: str) -> str:
    return hashlib.sha256((title + "\n" + body).encode()).hexdigest()


def _now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _b64(text: str) -> str:
    return base64.b64encode(text.encode()).decode()


def _sign(keys: Keys, payload: dict[str, Any]) -> str:
    canonical = json.dumps(
        {k: v for k, v in payload.items() if k != "sig"}, sort_keys=True, separators=(",", ":")
    )
    return hmac.new(keys.freeze, canonical.encode(), hashlib.sha256).hexdigest()


def _marker(keys: Keys, name: str, payload: dict[str, Any]) -> str:
    signed = {**payload, "sig": _sign(keys, payload)}
    return f"<!-- {name} {json.dumps(signed, separators=(',', ':'))} -->"


def _verified(keys: Keys, pattern: re.Pattern[str], comment_body: str) -> dict[str, Any] | None:
    match = pattern.search(comment_body or "")
    if not match:
        return None
    try:
        data = json.loads(match.group(1))
    except ValueError:
        return None
    if not isinstance(data, dict) or data.get("v") != 1 or not isinstance(data.get("sig"), str):
        return None
    if not hmac.compare_digest(data["sig"].encode(), _sign(keys, data).encode()):
        return None
    return data


def freeze_comment(
    keys: Keys, repo: str, number: int, title: str, body: str, at: str | None = None
) -> str:
    """The comment that freezes the text; raises FreezeTooLong over 65536 characters."""
    payload = {
        "v": 1,
        "repo": repo,
        "issue": number,
        "title_b64": _b64(title),
        "body_b64": _b64(body),
        "sha256": issue_sha256(title, body),
        "frozen_at": at or _now(),
    }
    text = f"{FREEZE_TEXT}\n{_marker(keys, 'castline-freeze', payload)}"
    if len(text) > MAX_COMMENT:
        raise FreezeTooLong("issue text too long to freeze")
    return text


def parse_freeze(keys: Keys, comment_body: str) -> Frozen | None:
    """The frozen text; None when absent, malformed or the signature does not verify."""
    data = _verified(keys, _FREEZE, comment_body)
    if data is None:
        return None
    try:
        title = base64.b64decode(data["title_b64"], validate=True).decode()
        body = base64.b64decode(data["body_b64"], validate=True).decode()
        frozen = Frozen(
            repo=str(data["repo"]),
            issue=int(data["issue"]),
            title=title,
            body=body,
            sha256=str(data["sha256"]),
            frozen_at=str(data["frozen_at"]),
        )
    except (KeyError, TypeError, ValueError, binascii.Error):
        return None
    if frozen.sha256 != issue_sha256(title, body):
        return None
    return frozen


def answer_comment(
    keys: Keys, repo: str, number: int, question: str, text: str, at: str | None = None
) -> str:
    """The signed comment that carries an answer of the owner to the next worker."""
    payload = {
        "v": 1,
        "repo": repo,
        "issue": number,
        "question_b64": _b64(question),
        "answer_b64": _b64(text),
        "at": at or _now(),
    }
    return f"{ANSWER_TEXT}\n{_marker(keys, 'castline-answer', payload)}"


def parse_answer(keys: Keys, comment_body: str, *, repo: str, number: int) -> Answer | None:
    """The answer recorded for `repo`#`number`; None when absent, malformed or not signed."""
    data = _verified(keys, _ANSWER, comment_body)
    if data is None or data.get("repo") != repo or data.get("issue") != number:
        return None
    try:
        return Answer(
            question=base64.b64decode(data["question_b64"], validate=True).decode(),
            text=base64.b64decode(data["answer_b64"], validate=True).decode(),
        )
    except (KeyError, TypeError, ValueError, binascii.Error):
        return None


def held_marker(keys: Keys, repo: str, number: int, live_sha: str, at: str | None = None) -> str:
    payload = {
        "v": 1,
        "repo": repo,
        "issue": number,
        "live_sha256": live_sha,
        "at": at or _now(),
    }
    return f"{HELD_TEXT}\n{_marker(keys, 'castline-held', payload)}"


def parse_held(
    keys: Keys, comment_body: str, *, repo: str | None = None, number: int | None = None
) -> str | None:
    """The live SHA-256 a valid held marker held for (optionally only for `repo`/`number`)."""
    data = _verified(keys, _HELD, comment_body)
    if data is None:
        return None
    sha = data.get("live_sha256")
    if not isinstance(sha, str) or not _SHA.fullmatch(sha):
        return None
    if repo is not None and data.get("repo") != repo:
        return None
    if number is not None and data.get("issue") != number:
        return None
    return sha
