from pathlib import Path

from castline_control.slot_labels import KEEP, SlotLabels


def test_a_worker_that_asks_for_work_builds_none_of_its_claims() -> None:
    labels = SlotLabels()
    labels.set("c1", "w1")
    labels.set("c2", "w2")
    labels.asks_for_work("w1")
    assert (labels.dropped("c1"), labels.dropped("c2"), labels.dropped("c9")) == (
        True,
        False,
        False,
    )
    labels.set("c1", "w3")  # handed out late to another worker
    assert labels.dropped("c1") is False


def test_survives_a_restart(tmp_path: Path) -> None:
    path = tmp_path / "state" / "slot-labels.json"
    labels = SlotLabels(path)
    labels.set("c1", "w1")
    labels.asks_for_work("w1")
    again = SlotLabels(path)
    assert (again.get("c1"), again.dropped("c1")) == ("w1", True)


def test_keeps_the_newest_claims_only() -> None:
    labels = SlotLabels()
    for n in range(KEEP + 1):
        labels.set(f"c{n}", "w")
    assert labels.get("c0") is None
    assert labels.get(f"c{KEEP}") == "w"


def test_an_unreadable_or_unwritable_file_stops_nothing(tmp_path: Path) -> None:
    path = tmp_path / "slot-labels.json"
    path.write_text("[]")
    labels = SlotLabels(path)
    labels.set("c1", "w1")
    assert SlotLabels(path).get("c1") == "w1"
    blocked = SlotLabels(path / "below-a-file.json")
    blocked.set("c1", "w1")
    assert blocked.get("c1") == "w1"
