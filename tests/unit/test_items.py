from castline_control import items

REPO = "o/r"


def test_parse_and_format_issue_and_spec() -> None:
    issue = items.parse("o/r#12")
    assert issue == items.Item(REPO, "issue", number=12)
    assert items.format_item(issue) == "o/r#12"
    assert items.cplat_item(issue) == "#12"
    spec = items.parse("o/r:spec-001")
    assert spec == items.Item(REPO, "spec", spec="001")
    assert items.format_item(spec) == "o/r:spec-001"
    assert items.cplat_item(spec) == "spec-001"


def test_parse_rejects_other_forms() -> None:
    for bad in ("nonsense", "o/r#abc", "o/r#", "o/r:001", "r#12", "o/r#12/x", ""):
        assert items.parse(bad) is None


def test_keys_and_objects() -> None:
    assert items.from_key(REPO, "issue-12") == items.Item(REPO, "issue", number=12)
    assert items.from_key(REPO, "spec-001") == items.Item(REPO, "spec", spec="001")
    assert items.from_key(REPO, "other") is None
    assert items.from_object({"repo": REPO, "issue": 4}) == items.Item(REPO, "issue", number=4)
    assert items.from_object({"repo": REPO, "spec": "001-foo"}) == items.Item(
        REPO, "spec", spec="001"
    )
    assert items.from_object({"repo": REPO}) is None
    assert items.from_object({"issue": 1}) is None
    assert items.parse("o/r#12").key == "issue-12"  # type: ignore[union-attr]


def _need(kind: str, number: int | None, reason: str = "r") -> dict[str, object]:
    obj = {"repo": REPO, "issue": number} if number is not None else {}
    return {"kind": kind, "reason": reason, "object": obj}


STATUS = {"slots": {"total": 2, "remote": []}, "queue": []}
ITEM = items.Item(REPO, "issue", number=14)


def test_waits_for_answer_only_for_escalation_and_answer() -> None:
    assert items.waits_for_answer(ITEM, {"items": [_need("escalation", 14)]})
    assert items.waits_for_answer(ITEM, {"items": [_need("answer", 14)]})
    assert not items.waits_for_answer(ITEM, {"items": [_need("hold", 14)]})
    assert not items.waits_for_answer(ITEM, {"items": [_need("escalation", 15)]})


def test_state_of_order() -> None:
    building = {
        "slots": {
            "total": 2,
            "remote": [{"phase": "building", "repo": REPO, "item": "issue-14", "slot": 1}],
        },
        "queue": ["issue-14"],
    }
    both = {"items": [_need("hold", 14, "why"), _need("stuck", 14)]}
    assert items.state_of(ITEM, building, both) == "building"
    assert items.state_of(ITEM, STATUS, both) == "held: why"
    assert items.state_of(ITEM, STATUS, {"items": [_need("stuck", 14)]}) == "stuck"
    budget = {"items": [_need("budget", None)]}
    assert items.state_of(ITEM, {**STATUS, "queue": ["issue-14"]}, budget) == (
        "waiting for the budget"
    )
    assert items.state_of(ITEM, {**STATUS, "queue": ["issue-14"]}, {"items": []}) == "ready"
    assert items.state_of(ITEM, STATUS, {"items": []}) == "not waiting"


def test_known() -> None:
    assert not items.known(ITEM, STATUS, {"items": []})
    assert items.known(ITEM, {**STATUS, "queue": ["issue-14"]}, {"items": []})
    assert items.known(ITEM, STATUS, {"items": [_need("hold", 14)]})


def test_the_dispatchers_own_names_and_rows() -> None:
    # `cplat dispatch status --json` names items `#14` and `spec 001`, and its rows name no repo
    assert items.from_key(REPO, "#14") == ITEM
    assert items.from_key(REPO, "spec 001") == items.Item(REPO, "spec", spec="001")
    row = {"phase": "building", "item": "#14", "slot": 1}
    assert items.of_slot(row, {"repo": REPO}) == ITEM
    assert items.of_slot(row, {}) is None
    assert items.building(ITEM, {"repo": REPO, "slots": {"remote": [row]}})
    assert not items.building(ITEM, {"repo": "x/y", "slots": {"remote": [row]}})
    assert items.state_of(ITEM, {**STATUS, "queue": [{"item": "#14"}]}, {"items": []}) == "ready"


def test_hold_reason() -> None:
    assert items.hold_reason(ITEM, {"items": [_need("hold", 14, "why")]}) == "why"
    assert items.hold_reason(ITEM, {"items": [_need("hold", 15), _need("stuck", 14)]}) is None
