"""Map from claim id to the worker that got it, for the status display only.

It is kept in a file, so after a restart of control status can still tell which unit lost its
worker.
"""

from __future__ import annotations

import json
import threading
from pathlib import Path

import structlog

KEEP = 50  # the newest claims; only building ones are ever shown

log = structlog.get_logger()


class SlotLabels:
    def __init__(self, path: Path | None = None) -> None:
        self._lock = threading.Lock()
        self._path = path
        self._labels: dict[str, str] = {}
        self._dropped: set[str] = set()
        self._load()

    def _load(self) -> None:
        if self._path is None:
            return
        try:
            doc = json.loads(self._path.read_text(encoding="utf-8"))
            self._labels = {str(k): str(v) for k, v in doc["labels"].items()}
            self._dropped = {str(c) for c in doc["dropped"]}
        except FileNotFoundError:
            return
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            log.warning("slot_labels_unreadable", error=type(exc).__name__)

    def _save(self) -> None:
        if self._path is None:
            return
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            part = self._path.with_suffix(".part")
            part.write_text(
                json.dumps({"labels": self._labels, "dropped": sorted(self._dropped)}),
                encoding="utf-8",
            )
            part.replace(self._path)
        except OSError as exc:  # a display map never stops a claim
            log.warning("slot_labels_not_saved", error=type(exc).__name__)

    def set(self, claim_id: str, worker_id: str) -> None:
        with self._lock:
            self._labels.pop(claim_id, None)
            self._labels[claim_id] = worker_id
            self._labels = dict(list(self._labels.items())[-KEEP:])
            self._dropped = {c for c in self._dropped if c in self._labels} - {claim_id}
            self._save()

    def get(self, claim_id: str) -> str | None:
        with self._lock:
            return self._labels.get(claim_id)

    def asks_for_work(self, worker_id: str) -> None:
        """A worker builds one unit per life: one that asks for work builds none of its claims."""
        with self._lock:
            mine = {c for c, w in self._labels.items() if w == worker_id} - self._dropped
            if mine:
                self._dropped |= mine
                self._save()

    def dropped(self, claim_id: str) -> bool:
        with self._lock:
            return claim_id in self._dropped
