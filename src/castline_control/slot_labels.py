"""Thread-safe map from claim id to the worker that holds the slot."""

from __future__ import annotations

import threading


class SlotLabels:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._labels: dict[str, str] = {}

    def set(self, claim_id: str, worker_id: str) -> None:
        with self._lock:
            self._labels[claim_id] = worker_id

    def get(self, claim_id: str) -> str | None:
        with self._lock:
            return self._labels.get(claim_id)
