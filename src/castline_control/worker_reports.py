"""Store of worker reports: one JSON file per worker, written atomically."""

from __future__ import annotations

import json
import os
import re
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

# A worker reports every 10 minutes, during a build too: after two missed reports it is gone.
MAX_AGE = timedelta(minutes=25)

_UNSAFE = re.compile(r"[^A-Za-z0-9._-]")


@dataclass(frozen=True)
class Report:
    worker_id: str
    received_at: str
    body: dict[str, Any]


def file_name(worker_id: str) -> str:
    safe = _UNSAFE.sub("_", worker_id)
    if safe in ("", ".", ".."):
        safe = safe.replace(".", "_") or "_"
    return f"{safe}.json"


def _is_current(received_at: str, now: datetime) -> bool:
    try:
        received = datetime.fromisoformat(received_at.replace("Z", "+00:00"))
    except ValueError:
        return False
    if received.tzinfo is None:
        received = received.replace(tzinfo=UTC)
    return now - received <= MAX_AGE


class WorkerReports:
    def __init__(self, directory: Path) -> None:
        self.dir = Path(directory)

    def save(self, worker_id: str, body: dict[str, Any], received_at: str) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        target = self.dir / file_name(worker_id)
        payload = {**body, "received_at": received_at}
        fd, tmp = tempfile.mkstemp(dir=self.dir, prefix=".tmp-", suffix=".part")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(payload, fh)
            Path(tmp).replace(target)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise

    def current(self, now: datetime) -> list[Report]:
        """The reports of workers that still run (a replaced worker's file stays)."""
        return [r for r in self.all() if _is_current(r.received_at, now)]

    def all(self) -> list[Report]:
        if not self.dir.is_dir():
            return []
        reports: list[Report] = []
        for path in sorted(self.dir.glob("*.json")):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if not isinstance(data, dict):
                continue
            received = str(data.pop("received_at", ""))
            worker = str(data.get("worker_id", path.stem))
            reports.append(Report(worker_id=worker, received_at=received, body=data))
        return reports
