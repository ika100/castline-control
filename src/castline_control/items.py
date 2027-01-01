"""Item ids of the API (`owner/name#N`, `owner/name:spec-NNN`) and the state of an item."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

_REPO = r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+"
_ISSUE_ID = re.compile(rf"({_REPO})#([0-9]+)")
_SPEC_ID = re.compile(rf"({_REPO}):spec-([0-9]+)")
_ISSUE_KEY = re.compile(r"(?:issue-|#)([0-9]+)")
_SPEC_KEY = re.compile(r"(?:spec[- ])?([0-9]+)(?:-.*)?")

WAITING_KINDS = ("escalation", "answer")
HOLD_REASON = "issue edited after triage"  # the one hold control raises itself


@dataclass(frozen=True)
class Item:
    repo: str
    kind: str  # "issue" | "spec"
    number: int | None = None
    spec: str | None = None  # the digits of spec-NNN, as written

    @property
    def key(self) -> str:
        """The dispatcher's item key: `issue-<N>` or `spec-<NNN>`."""
        return f"issue-{self.number}" if self.kind == "issue" else f"spec-{self.spec}"


def parse(item_id: str) -> Item | None:
    """The item an API `item_id` names, or None when it has neither form."""
    m = _ISSUE_ID.fullmatch(item_id)
    if m:
        return Item(m.group(1), "issue", number=int(m.group(2)))
    m = _SPEC_ID.fullmatch(item_id)
    if m:
        return Item(m.group(1), "spec", spec=m.group(2))
    return None


def format_item(item: Item) -> str:
    if item.kind == "issue":
        return f"{item.repo}#{item.number}"
    return f"{item.repo}:spec-{item.spec}"


def from_key(repo: str, key: str) -> Item | None:
    """The item of a dispatcher key (`issue-12`, `spec-001`) or of its name (`#12`, `spec 001`)."""
    m = _ISSUE_KEY.fullmatch(key)
    if m:
        return Item(repo, "issue", number=int(m.group(1)))
    if key.startswith(("spec-", "spec ")):
        m = _SPEC_KEY.fullmatch(key)
        if m:
            return Item(repo, "spec", spec=m.group(1))
    return None


def from_object(obj: Mapping[str, Any]) -> Item | None:
    """The item a `cplat needs --json` object (`repo` plus `issue` or `spec`) names."""
    repo = obj.get("repo")
    if not isinstance(repo, str):
        return None
    if obj.get("issue") is not None:
        try:
            return Item(repo, "issue", number=int(obj["issue"]))
        except (TypeError, ValueError):
            return None
    spec = obj.get("spec")
    if spec is not None:
        m = _SPEC_KEY.fullmatch(str(spec))
        if m:
            return Item(repo, "spec", spec=m.group(1))
    return None


def cplat_item(item: Item) -> str:
    """How `cplat dispatch answer` names the item: `#N` or `spec-NNN`."""
    return f"#{item.number}" if item.kind == "issue" else f"spec-{item.spec}"


def _same(a: Item | None, b: Item) -> bool:
    return a is not None and a.repo == b.repo and a.key == b.key


def need_items(needs: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    items = needs.get("items")
    return [n for n in items if isinstance(n, dict)] if isinstance(items, list) else []


def _of_item(item: Item, needs: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    return [n for n in need_items(needs) if _same(from_object(n.get("object") or {}), item)]


def waits_for_answer(item: Item, needs: Mapping[str, Any]) -> bool:
    return any(n.get("kind") in WAITING_KINDS for n in _of_item(item, needs))


def question_of(item: Item, needs: Mapping[str, Any]) -> str:
    """The reason of the item's newest need that waits for an answer: what the owner answers."""
    waiting = [n for n in _of_item(item, needs) if n.get("kind") in WAITING_KINDS]
    newest = max(waiting, key=lambda n: str(n.get("since") or ""), default={})
    return str(newest.get("reason") or "")


def hold_reason(item: Item, needs: Mapping[str, Any]) -> str | None:
    """Why the item is on hold; None when it is not."""
    for need in _of_item(item, needs):
        if need.get("kind") == "hold":
            return str(need.get("reason") or "")
    return None


def held_by_edit(item: Item, needs: Mapping[str, Any]) -> bool:
    """True when control itself holds the issue for an edit: the owner's answer may release it."""
    return item.kind == "issue" and any(
        n.get("kind") == "hold" and n.get("reason") == HOLD_REASON for n in _of_item(item, needs)
    )


def _queued(queue: Any, item: Item) -> bool:
    if not isinstance(queue, list):
        return False
    for entry in queue:
        key = entry.get("item") if isinstance(entry, dict) else entry
        if isinstance(key, str) and _same(from_key(item.repo, key), item):
            return True
    return False


def of_slot(row: Mapping[str, Any], status: Mapping[str, Any], line_repo: str = "") -> Item | None:
    """The item of a remote slot's row. The dispatcher's rows name no repo: it is the document's."""
    repo = row.get("repo") or status.get("repo") or line_repo
    return from_key(str(repo), str(row.get("item"))) if repo else None


def building(item: Item, status: Mapping[str, Any]) -> bool:
    remote = (status.get("slots") or {}).get("remote") or []
    return any(
        r.get("phase") == "building" and _same(of_slot(r, status, item.repo), item) for r in remote
    )


def known(item: Item, status: Mapping[str, Any], needs: Mapping[str, Any]) -> bool:
    """True when the dispatcher itself mentions the item (a claim, a need or the queue)."""
    return (
        building(item, status)
        or _queued(status.get("queue"), item)
        or any(_same(from_object(n.get("object") or {}), item) for n in need_items(needs))
    )


def state_of(item: Item, status: Mapping[str, Any], needs: Mapping[str, Any]) -> str:
    """Why an item waits for no answer: the first of building, held, stuck, budget, ready."""
    if building(item, status):
        return "building"
    mine = _of_item(item, needs)
    for n in mine:
        if n.get("kind") == "hold":
            return f"held: {n.get('reason')}"
    if any(n.get("kind") == "stuck" for n in mine):
        return "stuck"
    if any(n.get("kind") == "budget" for n in need_items(needs)):
        return "waiting for the budget"
    if _queued(status.get("queue"), item):
        return "ready"
    return "not waiting"
