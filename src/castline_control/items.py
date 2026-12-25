"""Item ids of the API (`owner/name#N`, `owner/name:spec-NNN`) and the state of an item."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

_REPO = r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+"
_ISSUE_ID = re.compile(rf"({_REPO})#([0-9]+)")
_SPEC_ID = re.compile(rf"({_REPO}):spec-([0-9]+)")
_ISSUE_KEY = re.compile(r"issue-([0-9]+)")
_SPEC_KEY = re.compile(r"(?:spec-)?([0-9]+)(?:-.*)?")

WAITING_KINDS = ("escalation", "answer")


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
    """The item of a dispatcher item key such as `issue-12` or `spec-001`."""
    m = _ISSUE_KEY.fullmatch(key)
    if m:
        return Item(repo, "issue", number=int(m.group(1)))
    if key.startswith("spec-"):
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


def waits_for_answer(item: Item, needs: Mapping[str, Any]) -> bool:
    return any(
        n.get("kind") in WAITING_KINDS and _same(from_object(n.get("object") or {}), item)
        for n in need_items(needs)
    )


def _queued(queue: Any, item: Item) -> bool:
    if not isinstance(queue, list):
        return False
    for entry in queue:
        key = entry.get("item") if isinstance(entry, dict) else entry
        if isinstance(key, str) and key == item.key:
            return True
    return False


def building(item: Item, status: Mapping[str, Any]) -> bool:
    remote = (status.get("slots") or {}).get("remote") or []
    return any(
        r.get("phase") == "building"
        and r.get("repo") == item.repo
        and _same(from_key(item.repo, str(r.get("item"))), item)
        for r in remote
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
    mine = [n for n in need_items(needs) if _same(from_object(n.get("object") or {}), item)]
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
