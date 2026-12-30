import json
from datetime import UTC, datetime
from pathlib import Path

from castline_control.slot_labels import SlotLabels
from castline_control.worker_reports import WorkerReports


def test_save_and_all(tmp_path: Path) -> None:
    reports = WorkerReports(tmp_path / "w")
    reports.save("a/b c", {"worker_id": "a/b c", "n": 1}, "2026-01-01T00:00:00Z")
    files = list((tmp_path / "w").iterdir())
    assert [f.name for f in files] == ["a_b_c.json"]
    assert json.loads(files[0].read_text())["received_at"] == "2026-01-01T00:00:00Z"
    [r] = reports.all()
    assert r.worker_id == "a/b c"
    assert r.body["n"] == 1
    assert r.received_at == "2026-01-01T00:00:00Z"


def test_overwrite_and_empty(tmp_path: Path) -> None:
    reports = WorkerReports(tmp_path / "none")
    assert reports.all() == []
    reports.save("w1", {"n": 1}, "t1")
    reports.save("w1", {"n": 2}, "t2")
    [r] = reports.all()
    assert r.body["n"] == 2


def test_slot_labels() -> None:
    labels = SlotLabels()
    assert labels.get("c1") is None
    labels.set("c1", "w1")
    assert labels.get("c1") == "w1"


def test_current_leaves_out_workers_that_stopped_reporting(tmp_path: Path) -> None:
    reports = WorkerReports(tmp_path / "w")
    reports.save("runs", {}, "2026-12-30T18:20:00Z")
    reports.save("missed-one", {}, "2026-12-30T18:05:00Z")
    reports.save("replaced", {}, "2026-12-30T10:00:00Z")
    reports.save("no-time", {}, "")
    now = datetime(2026, 12, 30, 18, 29, tzinfo=UTC)
    assert [r.worker_id for r in reports.current(now)] == ["missed-one", "runs"]
    assert len(reports.all()) == 4
