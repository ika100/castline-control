"""Acceptance tests AC-001.6 (status), AC-001.7 (pause, resume, budget), AC-001.8 (notifications),
AC-001.9 (owner sign-in), AC-001.10 (answer) and AC-001.11 (install check), API and castline-ctl."""

# ruff: noqa: E501
from __future__ import annotations

import json
from urllib.parse import quote

import pytest
from acceptance_support import LINE, NON_ADMIN, OWNER, STORE, SYSTEM, WORKER, claim_doc

ISSUE_14 = quote(f"{LINE}#14", safe="")


def _status(world):
    r = world.client.get("/v1/status", headers=OWNER)
    assert r.status_code == 200, r.text
    return r.json()


def _report_checks(world, worker_id="w1", checks=None, expires="2026-12-29T00:00:00Z"):
    body = {
        "sdlc_foundry_version": "6.0.0",
        "checks": checks
        if checks is not None
        else [{"name": "allowlisted host", "status": "ok", "fix": None}],
        "claude_credential_expires_at": expires,
    }
    r = world.client.post(f"/v1/workers/{worker_id}/checks", json=body, headers=WORKER)
    assert r.status_code == 204, r.text


# ----- AC-001.6


def test_status_idle_line_shows_two_idle_slots_and_budget(world):  # AC-001.6
    doc = _status(world)
    assert doc["schema"] == 1
    assert doc["line_state"] == "running"
    assert [s["state"] for s in doc["slots"]] == ["idle", "idle"]
    assert all(
        s["claim_id"] is None and s["item_id"] is None and s["since"] is None for s in doc["slots"]
    )
    assert doc["needs"] == []
    assert doc["budget"] == {
        "daily_usd": 20.0,
        "used_usd": 3.2,
        "usage_unknown": False,
        "resets_at": "2026-12-25T00:00:00Z",
        "reached": False,
    }


def test_status_shows_building_slot_with_worker_label_and_since(world):  # AC-001.6
    world.dispatcher.next_claims = [claim_doc(12)]
    assert (
        world.client.post(
            "/v1/slots/claim", json={"worker_id": "castline-worker-1"}, headers=WORKER
        ).status_code
        == 200
    )
    slots = _status(world)["slots"]
    building = [s for s in slots if s["state"] == "building"]
    assert len(building) == 1
    assert building[0]["item_id"] == f"{LINE}#12"
    assert building[0]["claim_id"] == "issue-12.1-5f2a9c1e"
    assert building[0]["since"] == "2026-12-24T10:00:00Z"
    assert building[0]["worker_id"] == "castline-worker-1"
    assert building[0]["lease_expires_at"] == "2026-12-24T15:00:00Z"
    assert [s["state"] for s in slots].count("idle") == 1


def test_status_lists_held_stuck_escalated_and_budget_needs_with_reasons(world):  # AC-001.6
    world.dispatcher.need("hold", "issue edited after triage", 14)
    world.dispatcher.need("stuck", "slot lost twice", 15)
    world.dispatcher.need("escalation", "spec is ambiguous", 16)
    world.dispatcher.need("budget", "daily budget of $20.00 reached", None)
    doc = _status(world)
    got = {(n["kind"], n["reason"], n["item_id"], n["waits_for_answer"]) for n in doc["needs"]}
    assert got == {
        ("hold", "issue edited after triage", f"{LINE}#14", False),
        ("stuck", "slot lost twice", f"{LINE}#15", False),
        ("escalation", "spec is ambiguous", f"{LINE}#16", True),
        ("budget", "daily budget of $20.00 reached", None, False),
    }
    assert doc["budget"]["reached"] is True
    assert all(n["since"] == "2026-12-24T09:00:00Z" for n in doc["needs"])


def test_status_budget_reports_unknown_usage(world):  # AC-001.6
    world.dispatcher.unknown_tokens = ["issue-12.1"]
    world.dispatcher.used_usd = 20.0
    budget = _status(world)["budget"]
    assert budget["usage_unknown"] is True
    assert budget["reached"] is True


@pytest.mark.parametrize(("building", "expected"), [(False, "paused, drained"), (True, "paused")])
def test_status_line_state_paused_and_drained(world, building, expected):  # AC-001.6
    if building:
        world.dispatcher.build(12)
    world.dispatcher.paused = {"since": "2026-12-24T11:00:00Z"}
    assert _status(world)["line_state"] == expected


def test_status_credentials_only_within_14_days_or_unknown(world):  # AC-001.6
    _report_checks(world, "w-soon", expires="2026-12-29T00:00:00Z")
    _report_checks(world, "w-late", expires="2027-03-01T00:00:00Z")
    _report_checks(world, "w-unknown", expires=None)
    creds = {c["name"]: c for c in _status(world)["credentials"]}
    assert creds["claude credential (w-soon)"] == {
        "name": "claude credential (w-soon)",
        "expires_at": "2026-12-29T00:00:00Z",
        "expiry_unknown": False,
    }
    assert creds["claude credential (w-unknown)"]["expiry_unknown"] is True
    assert creds["claude credential (w-unknown)"]["expires_at"] is None
    assert (
        creds["claude credential (control)"]["expiry_unknown"] is True
    )  # CASTLINE_CLAUDE_EXPIRES_AT unset
    assert "claude credential (w-late)" not in creds


def test_status_control_credential_with_known_expiry(build_world):  # AC-001.6
    world = build_world(env={"CASTLINE_CLAUDE_EXPIRES_AT": "2026-12-30T00:00:00Z"})
    creds = {c["name"]: c for c in _status(world)["credentials"]}
    assert creds["claude credential (control)"]["expires_at"] == "2026-12-30T00:00:00Z"
    world2 = build_world(env={"CASTLINE_CLAUDE_EXPIRES_AT": "2027-06-01T00:00:00Z"})
    assert "claude credential (control)" not in {c["name"] for c in _status(world2)["credentials"]}


def test_status_dispatcher_failure_is_503(world):  # AC-001.6
    world.dispatcher.status_fails = True
    r = world.client.get("/v1/status", headers=OWNER)
    assert r.status_code == 503
    assert r.json()["detail"]["code"] == "dispatcher_failed"


def test_ctl_status_json_prints_the_document(world, ctl):  # AC-001.6
    code, out = ctl("status", "--json")
    assert code == 0
    assert json.loads(out) == _status(world)


def test_ctl_status_text(world, ctl):  # AC-001.6
    world.dispatcher.build(12, slot=2)
    world.dispatcher.need("escalation", "spec is ambiguous", 14)
    code, out = ctl("status")
    assert code == 0
    lines = out.splitlines()
    assert lines[0] == "line: running"
    assert lines[1] == "slot 1: idle"
    assert lines[2].startswith(
        f"slot 2: building {LINE}#12 since 2026-12-24T10:00:00Z (lease until 14:00:00Z"
    )
    assert "needs:" in lines
    assert any(
        ln.strip().startswith(f"escalation {LINE}#14: spec is ambiguous")
        and f"castline answer {LINE}#14 <text>" in ln
        for ln in lines
    )
    assert any(
        ln.startswith("budget: $3.20 of $20.00 today, resets 2026-12-25T00:00:00Z") for ln in lines
    )
    assert "credentials:" in lines
    assert any("claude credential (control): expiry unknown" in ln for ln in lines)


def test_ctl_status_without_needs_says_none(world, ctl):  # AC-001.6
    code, out = ctl("status")
    assert code == 0
    assert "needs: none" in out.splitlines()


# ----- AC-001.7


def test_pause_passes_drain_to_dispatcher_and_status_shows_state(world):  # AC-001.7
    world.dispatcher.build(12)
    r = world.client.post("/v1/line/pause", headers=OWNER)
    assert r.status_code == 200
    assert r.json() == {"line_state": "paused"}  # a unit still runs
    (args,) = world.dispatcher.calls_of("dispatch pause")
    assert "--drain" in args
    assert _status(world)["line_state"] == "paused"
    assert len(world.dispatcher.remote) == 1  # the running unit is untouched
    world.dispatcher.remote.clear()
    assert _status(world)["line_state"] == "paused, drained"


def test_pause_without_running_unit_is_drained_and_resume_runs_again(world):  # AC-001.7
    assert world.client.post("/v1/line/pause", headers=OWNER).json() == {
        "line_state": "paused, drained"
    }
    r = world.client.post("/v1/line/resume", headers=OWNER)
    assert r.status_code == 200
    assert r.json() == {"line_state": "running"}
    assert len(world.dispatcher.calls_of("dispatch resume")) == 1
    assert _status(world)["line_state"] == "running"


def test_paused_line_hands_out_no_claim_with_dispatchers_reason(world):  # AC-001.7
    assert world.client.post("/v1/line/pause", headers=OWNER).status_code == 200
    (pause,) = world.dispatcher.calls_of("dispatch pause")
    assert "--drain" in pause
    world.dispatcher.null_reason = "paused"
    r = world.client.post("/v1/slots/claim", json={"worker_id": "w"}, headers=WORKER)
    assert r.status_code == 204
    assert r.headers["X-Castline-Reason"] == "paused"
    # the claim is still the dispatcher's decision, and control sent nothing about the pause
    assert len(world.dispatcher.calls_of("dispatch claim")) == 1
    assert "notify" not in world.dispatcher.verbs()


def test_budget_reached_hands_out_no_claim_and_control_never_stops_units(world):  # AC-001.7
    world.dispatcher.build(12)
    world.dispatcher.used_usd = 21.0
    world.dispatcher.null_reason = "budget"
    r = world.client.post("/v1/slots/claim", json={"worker_id": "w"}, headers=WORKER)
    assert r.status_code == 204
    # control derives "reached" itself: usage at or above a positive limit, no budget need needed
    budget = _status(world)["budget"]
    assert budget["reached"] is True
    assert budget["daily_usd"] == 20.0
    assert budget["used_usd"] == 21.0
    # control stops nothing: it never pauses, never kills a unit
    assert not {"dispatch pause", "dispatch resume"} & set(world.dispatcher.verbs())
    # the budget setting is the dispatcher's (.platform/dispatch.yml), control holds none
    assert not [f for f in type(world.settings).model_fields if "budget" in f.lower()]
    assert not [p for p in world.state_dir.rglob("*") if "budget" in p.name.lower()]
    # raising it elsewhere changes the derived view at once: control keeps no copy
    world.dispatcher.limit_usd = 50.0
    again = _status(world)["budget"]
    assert again["daily_usd"] == 50.0
    assert again["reached"] is False
    # a budget need alone also reads as reached
    world.dispatcher.need("budget", "daily budget reached", None)
    assert _status(world)["budget"]["reached"] is True


def test_ctl_pause_and_resume_print_line_state(world, ctl):  # AC-001.7
    assert ctl("pause") == (0, "line: paused, drained\n")
    assert ctl("resume") == (0, "line: running\n")


# ----- AC-001.8


def test_control_sends_no_notification_of_its_own(world):  # AC-001.8
    world.dispatcher.next_claims = [claim_doc(12)]
    world.client.post("/v1/slots/claim", json={"worker_id": "w"}, headers=WORKER)
    world.client.post("/v1/line/pause", headers=OWNER)
    world.client.post("/v1/line/resume", headers=OWNER)
    world.dispatcher.report_results = [(0, "reported\n", "")]
    body = {
        "schema": 1,
        "claim_id": "issue-12.1-5f2a9c1e",
        "outcome": "done",
        "admission_value": world.admission_value(),
    }
    world.client.post(
        "/v1/claims/issue-12.1-5f2a9c1e/outcome", json=body, headers=world.claim_headers()
    )
    verbs = world.dispatcher.verbs()
    assert "notify" not in verbs
    # no call outside the dispatcher's verbs (a mail or webhook tool would be an unrecognised call)
    assert len(verbs) == len(world.dispatcher.calls), world.dispatcher.calls


def test_edited_issue_hold_is_raised_through_the_dispatcher_only(world):  # AC-001.8
    from acceptance_support import issue_request

    from castline_control import admission, freeze

    world.gh.add_comment(
        freeze.freeze_comment(
            world.keys(),
            LINE,
            12,
            "Crash on start",
            "It crashes.\nSteps: run it.",
            "2026-12-24T10:00:00Z",
        )
    )
    world.gh.labels.add("castline-frozen")
    world.gh.issue["body"] = "changed"
    for _ in range(3):
        admission.decide(issue_request(12), world.github_app(), world.cplat(), world.keys())
    # raised exactly once, through `cplat dispatch hold`, over three admissions
    (hold,) = world.dispatcher.calls_of("dispatch hold")
    assert hold[hold.index("hold") + 1] == "issue-12"
    assert hold[hold.index("--reason") + 1] == "issue edited after triage"
    # the dispatcher notifies; control has no other way out
    verbs = world.dispatcher.verbs()
    assert "notify" not in verbs
    assert len(verbs) == len(world.dispatcher.calls), world.dispatcher.calls


class _NotifyingDispatcher:
    """The fake dispatcher plus sdlc-foundry's `notify --once`: one delivery per item and reason."""

    def __init__(self, inner):
        self._inner = inner
        self.delivered: list[tuple[str, str]] = []

    def __getattr__(self, name):
        return getattr(self._inner, name)

    def run(self, args, **kwargs):
        result = self._inner.run(args, **kwargs)
        argv = [str(a) for a in args]
        if "notify" in argv:
            assert "--once" in argv, argv
            for need in self._inner.needs:
                key = (need["id"], need["reason"])
                if key not in self.delivered:
                    self.delivered.append(key)
        return result


def _ticker(world, tmp_path):
    """A ticker over the world's dispatcher, with a system clone present on disk."""
    from castline_control.cplat import Cplat
    from castline_control.ticker import Ticker

    system_clone = tmp_path / "system-clone"
    system_clone.mkdir()

    class Sync:
        def refresh(self):
            return None

        @property
        def system_clone(self):
            return system_clone

    notifier = _NotifyingDispatcher(world.dispatcher)
    cplat = Cplat(notifier, world.settings, lambda: "ghs_control_token")
    ticker = Ticker(Sync(), cplat, world.github_app(), world.keys(), world.settings, 60.0)
    return ticker, notifier, system_clone


@pytest.mark.parametrize(
    ("kind", "reason", "number"),
    [
        ("escalation", "spec is ambiguous", 16),
        ("hold", "issue edited after triage", 14),
        ("stuck", "slot lost twice", 15),
        ("budget", "daily budget of $20.00 reached", None),
    ],
)
def test_raised_need_is_notified_once_through_the_dispatchers_notify(
    world, tmp_path, kind, reason, number
):  # AC-001.8
    world.dispatcher.need(kind, reason, number)
    ticker, notifier, system_clone = _ticker(world, tmp_path)
    for _ in range(3):  # a repeat of the same need sends nothing more
        ticker.tick()
    calls = world.dispatcher.calls_of("notify")
    assert len(calls) == 3  # every pass runs the dispatcher's notifier ...
    for args in calls:
        assert "--once" in args
        assert args[args.index("--repo-dir") + 1] == str(system_clone)
    # ... which delivers the need once, naming the reason
    assert len(notifier.delivered) == 1
    assert notifier.delivered[0][1] == reason
    # control sends nothing itself: every call is a cplat verb, notify among them
    assert len(world.dispatcher.verbs()) == len(world.dispatcher.calls), world.dispatcher.calls


def test_each_item_and_reason_is_notified_once_and_the_budget_once(world, tmp_path):  # AC-001.8
    world.dispatcher.need("escalation", "spec is ambiguous", 16)
    ticker, notifier, _ = _ticker(world, tmp_path)
    ticker.tick()
    world.dispatcher.need("budget", "daily budget of $20.00 reached", None)
    world.dispatcher.need("stuck", "slot lost twice", 15)
    ticker.tick()
    ticker.tick()
    reasons = sorted(r for _, r in notifier.delivered)
    assert reasons == [
        "daily budget of $20.00 reached",
        "slot lost twice",
        "spec is ambiguous",
    ]


def test_answer_waiting_item_is_notified_before_the_owner_answers(world, tmp_path):  # AC-001.8
    world.dispatcher.need("escalation", "which option?", 14)
    ticker, notifier, _ = _ticker(world, tmp_path)
    ticker.tick()
    assert [r for _, r in notifier.delivered] == ["which option?"]
    assert world.dispatcher.answers == []  # nobody answered yet: the notice came first


def test_pause_start_and_merge_send_no_notification_even_when_the_ticker_runs(
    world, tmp_path
):  # AC-001.8
    ticker, notifier, _ = _ticker(world, tmp_path)
    world.dispatcher.next_claims = [claim_doc(12)]
    world.client.post("/v1/slots/claim", json={"worker_id": "w"}, headers=WORKER)  # a start
    world.client.post("/v1/line/pause", headers=OWNER)
    world.client.post("/v1/line/resume", headers=OWNER)
    world.dispatcher.report_results = [(0, "reported\n", "")]
    body = {
        "schema": 1,
        "claim_id": "issue-12.1-5f2a9c1e",
        "outcome": "done",
        "admission_value": world.admission_value(),
    }
    world.client.post(
        "/v1/claims/issue-12.1-5f2a9c1e/outcome", json=body, headers=world.claim_headers()
    )  # a merge
    ticker.tick()
    ticker.tick()
    assert notifier.delivered == []  # no need is raised: the notifier delivers nothing


# ----- AC-001.9

GUARDED = [
    ("GET", "/v1/status", None),
    ("POST", "/v1/line/pause", None),
    ("POST", "/v1/line/resume", None),
    ("POST", f"/v1/items/{ISSUE_14}/answer", {"text": "go ahead"}),
]


@pytest.mark.parametrize(("method", "path", "body"), GUARDED + [("GET", "/v1/check", None)])
@pytest.mark.parametrize(
    "headers", [{}, {"Authorization": "Basic YWxpY2U6cHc="}, {"Authorization": "Bearer "}]
)
def test_owner_call_without_sign_in_is_401(world, method, path, body, headers):  # AC-001.9
    world.dispatcher.need("escalation", "needs an answer", 14)
    r = world.client.request(method, path, json=body, headers=headers)
    assert r.status_code == 401
    detail = r.json()["detail"]
    assert detail["code"] == "github_signin_missing"
    assert "sign-in" in detail["message"]
    assert world.dispatcher.calls == []
    assert world.dispatcher.paused is None
    assert world.dispatcher.answers == []


@pytest.mark.parametrize(("method", "path", "body"), GUARDED + [("GET", "/v1/check", None)])
def test_owner_call_without_admin_is_403(world, method, path, body):  # AC-001.9
    world.dispatcher.need("escalation", "needs an answer", 14)
    r = world.client.request(method, path, json=body, headers=NON_ADMIN)
    assert r.status_code == 403
    detail = r.json()["detail"]
    assert detail["code"] == "admin_required"
    assert "bob" in detail["message"]
    assert SYSTEM in detail["message"]
    assert world.dispatcher.calls == []
    assert world.dispatcher.paused is None
    assert world.dispatcher.answers == []


def test_owner_call_with_token_github_rejects_is_401(world):  # AC-001.9
    r = world.client.get("/v1/status", headers={"Authorization": "Bearer revoked"})
    assert r.status_code == 401
    assert r.json()["detail"]["code"] == "github_signin_missing"
    assert world.dispatcher.calls == []


def test_admin_is_served_by_all_four_calls(world):  # AC-001.9
    world.dispatcher.need("escalation", "needs an answer", 14)
    assert world.client.get("/v1/status", headers=OWNER).status_code == 200
    assert world.client.post("/v1/line/pause", headers=OWNER).status_code == 200
    assert world.client.post("/v1/line/resume", headers=OWNER).status_code == 200
    r = world.client.post(f"/v1/items/{ISSUE_14}/answer", json={"text": "go ahead"}, headers=OWNER)
    assert r.status_code == 200


def test_worker_bearer_is_not_an_owner_sign_in(world):  # AC-001.9
    r = world.client.post("/v1/line/pause", headers=WORKER)
    assert r.status_code in (401, 403)
    assert world.dispatcher.paused is None


def test_ctl_without_sign_in_prints_message_and_exits_2(world, ctl):  # AC-001.9
    code, out = ctl("status", token=None)
    assert code == 2
    assert "sign-in" in out


def test_ctl_without_admin_exits_2_and_changes_nothing(world, ctl):  # AC-001.9
    code, out = ctl("pause", token="user-token")
    assert code == 2
    assert "bob" in out
    assert world.dispatcher.paused is None


def test_ctl_unlisted_answer_exits_3(world, ctl):  # AC-001.9
    import httpx

    code, out = ctl("status", override=httpx.Response(500, text="boom"))
    assert code == 3
    assert "control answered unexpectedly; retrying" in out


def test_ctl_timeout_exits_3(world, ctl):  # AC-001.9
    import httpx

    code, out = ctl("status", override=httpx.ReadTimeout("slow"))
    assert code == 3
    assert "control did not answer within 10 s" in out


# ----- AC-001.10


def _answer(world, item_id=ISSUE_14, text="use the second option", headers=OWNER):
    return world.client.post(f"/v1/items/{item_id}/answer", json={"text": text}, headers=headers)


def test_answer_for_waiting_item_goes_to_dispatcher(world):  # AC-001.10
    world.dispatcher.need("escalation", "which option?", 14)
    r = _answer(world)
    assert r.status_code == 200
    assert r.json() == {"item_id": f"{LINE}#14", "state": "answered"}
    (args,) = world.dispatcher.answers
    assert "#14" in args
    assert args[args.index("--answer") + 1] == "use the second option"


def test_next_claim_after_answer_names_branch_and_commit(world):  # AC-001.10
    world.dispatcher.need("escalation", "which option?", 14)
    assert _answer(world).status_code == 200
    # the resume claim exists only because of this answer: it is built from the answered item
    (answered,) = world.dispatcher.answers
    assert "#14" in answered
    resume = claim_doc(14, 2, "11112222", branch="castline/issue-14", commit="0123456789abcdef")
    world.dispatcher.needs.clear()
    world.dispatcher.next_claims = [resume]
    r = world.client.post("/v1/slots/claim", json={"worker_id": "w"}, headers=WORKER)
    assert r.status_code == 200
    assert r.json()["item"] == "issue-14"
    assert r.json()["claim_id"].startswith("issue-14.2-")
    assert r.json()["branch"] == "castline/issue-14"
    assert r.json()["commit"] == "0123456789abcdef"
    # control passed the dispatcher's document through, adding nothing of its own
    assert r.json() == resume


@pytest.mark.parametrize(
    ("setup", "state"),
    [
        ("building", "building"),
        ("hold", "held: issue edited after triage"),
        ("stuck", "stuck"),
        ("budget", "waiting for the budget"),
        ("ready", "ready"),
        ("none", "not waiting"),
    ],
)
def test_answer_for_item_not_waiting_is_409_naming_state(world, setup, state):  # AC-001.10
    if setup == "building":
        world.dispatcher.build(14)
    elif setup == "hold":
        world.dispatcher.need("hold", "issue edited after triage", 14)
    elif setup == "stuck":
        world.dispatcher.need("stuck", "slot lost twice", 14)
    elif setup == "budget":
        world.dispatcher.need("budget", "daily budget reached", None)  # not in the queue
    elif setup == "ready":
        world.dispatcher.queue = ["issue-14"]
    r = _answer(world)
    assert r.status_code == 409
    detail = r.json()["detail"]
    assert detail["code"] == "not_waiting"
    assert f"item {LINE}#14 is {state}, it waits for no answer" == detail["message"]
    assert world.dispatcher.answers == []


@pytest.mark.parametrize("item", ["other%2Frepo%2312", "nonsense", f"{quote(LINE, safe='')}%23abc"])
def test_answer_for_unknown_item_is_404(world, item):  # AC-001.10
    r = _answer(world, item)
    assert r.status_code == 404
    assert r.json()["detail"]["code"] == "unknown_item"
    assert world.dispatcher.answers == []


SPEC_1 = quote(f"{LINE}:spec-001", safe="")


def _make_spec_dir(world, spec="001-foo"):
    """Create docs/specs/<spec> in the clone control passes to the dispatcher (`--repo <clone>`)."""
    from pathlib import Path

    world.client.post("/v1/slots/claim", json={"worker_id": "w"}, headers=WORKER)
    (args,) = world.dispatcher.calls_of("dispatch claim")
    clone = Path(args[args.index("--repo") + 1])
    (clone / "docs" / "specs" / spec).mkdir(parents=True)
    world.dispatcher.calls.clear()
    return clone


@pytest.mark.parametrize(("setup", "state"), [("building", "building"), ("ready", "ready")])
def test_answer_for_spec_not_waiting_is_409_naming_state(world, setup, state):  # AC-001.10
    _make_spec_dir(world)
    if setup == "building":
        world.dispatcher.remote.append(
            {
                "slot": 1,
                "claim_id": "spec-001.1-5f2a9c1e",
                "phase": "building",
                "repo": LINE,
                "item": "spec-001",
                "claimed_at": "2026-12-24T10:00:00Z",
                "lease_expires_at": "2026-12-24T14:00:00Z",
            }
        )
    else:
        world.dispatcher.queue = ["spec-001"]
    r = _answer(world, SPEC_1)
    assert r.status_code == 409
    detail = r.json()["detail"]
    assert detail["code"] == "not_waiting"
    assert detail["message"] == f"item {LINE}:spec-001 is {state}, it waits for no answer"
    assert world.dispatcher.answers == []


def test_answer_for_spec_without_directory_in_clone_is_404(world):  # AC-001.10
    _make_spec_dir(world, "001-foo")  # only spec 001 exists in the clone
    item = quote(f"{LINE}:spec-999", safe="")
    r = _answer(world, item)
    assert r.status_code == 404
    assert r.json()["detail"] == {
        "code": "unknown_item",
        "message": f"unknown item {LINE}:spec-999",
    }
    assert world.dispatcher.answers == []


@pytest.mark.parametrize("text", ["", "x" * 4001])
def test_answer_text_bounds_are_422(world, text):  # AC-001.10
    world.dispatcher.need("escalation", "which option?", 14)
    r = _answer(world, text=text)
    assert r.status_code == 422
    assert world.dispatcher.answers == []


def test_ctl_answer_prints_item(world, ctl):  # AC-001.10
    world.dispatcher.need("escalation", "which option?", 14)
    code, out = ctl("answer", f"{LINE}#14", "go ahead")
    assert (code, out) == (0, f"answered: {LINE}#14\n")
    assert "go ahead" in world.dispatcher.answers[0]


def test_ctl_answer_not_waiting_prints_message_and_exits_2(world, ctl):  # AC-001.10
    code, out = ctl("answer", f"{LINE}#14", "go ahead")
    assert code == 2
    assert f"item {LINE}#14 is" in out
    assert world.dispatcher.answers == []


# ----- AC-001.11


def _checks(world):
    r = world.client.get("/v1/check", headers=OWNER)
    assert r.status_code == 200, r.text
    return r.json()


def test_check_passes_when_everything_is_in_place(world):  # AC-001.11
    _report_checks(world)
    doc = _checks(world)
    assert doc["passed"] is True, doc
    assert all(c["status"] == "ok" for c in doc["checks"])
    names = [c["name"] for c in doc["checks"]]
    for expected in (
        "github app key",
        f"app installed on {LINE}",
        f"app installed on {STORE}",
        "run store setting",
        "run store private",
        "run store writable",
        "branch protection on main",
        "secret scanning and push protection",
        "daily budget setting",
        "claude credential (control)",
        "w1: allowlisted host",
    ):
        assert expected in names


def test_check_lists_every_failing_piece_in_one_run_with_fixes(build_world):  # AC-001.11
    world = build_world(drop=("CLAUDE_CODE_OAUTH_TOKEN",))
    world.gh.app_ok = False
    world.gh.installed = set()
    world.gh.store_private = False
    world.gh.install_contents = "read"
    world.gh.protected = False
    world.gh.scanning = False
    world.dispatcher.limit_usd = None
    _report_checks(
        world,
        "w1",
        checks=[
            {
                "name": "claude credential",
                "status": "fail",
                "fix": "run claude setup-token on the worker",
            },
            {
                "name": "allowlisted host",
                "status": "fail",
                "fix": "allow api.anthropic.com in the egress list",
            },
        ],
    )
    doc = _checks(world)
    failing = {c["name"]: c for c in doc["checks"] if c["status"] == "fail"}
    assert doc["passed"] is False
    for expected in (
        "github app key",
        f"app installed on {LINE}",
        f"app installed on {STORE}",
        "run store private",
        "run store writable",
        "branch protection on main",
        "secret scanning and push protection",
        "daily budget setting",
        "claude credential (control)",
        "w1: claude credential",
        "w1: allowlisted host",
    ):
        assert expected in failing, (expected, sorted(failing))
    for c in failing.values():
        assert c["fix"]
        assert len(c["fix"]) <= 200
        assert "\n" not in c["fix"]
    assert failing["w1: allowlisted host"]["fix"] == "allow api.anthropic.com in the egress list"


def test_check_fails_run_store_setting_when_unset(build_world):  # AC-001.11
    world = build_world(drop=("CPLAT_RUNS_REPO",))
    doc = _checks(world)
    failing = {c["name"]: c for c in doc["checks"] if c["status"] == "fail"}
    assert "CPLAT_RUNS_REPO" in failing["run store setting"]["fix"]
    assert doc["passed"] is False
    # one failure never stops the others: they are still reported, and ok
    status = {c["name"]: c["status"] for c in doc["checks"]}
    for other in (
        "github app key",
        f"app installed on {LINE}",
        "branch protection on main",
        "secret scanning and push protection",
        "daily budget setting",
        "claude credential (control)",
    ):
        assert status[other] == "ok", (other, status)
    assert "worker reports" in status


def test_check_fails_unreachable_run_store_with_a_fix(build_world):  # AC-001.11
    import httpx
    from acceptance_support import FakeGitHub

    class StoreDownGitHub(FakeGitHub):
        def handler(self, request):
            if request.url.path.startswith(f"/repos/{STORE}"):
                self.requests.append(request)
                raise httpx.ConnectError("run store unreachable", request=request)
            return super().handler(request)

    world = build_world(gh=StoreDownGitHub())
    doc = _checks(world)  # the check answers 200 itself, it does not fail with the store
    assert doc["passed"] is False
    status = {c["name"]: c for c in doc["checks"]}
    assert status["run store private"]["status"] == "fail"
    assert STORE in status["run store private"]["fix"]
    assert 0 < len(status["run store private"]["fix"]) <= 200
    assert status["github app key"]["status"] == "ok"
    assert status["branch protection on main"]["status"] == "ok"


def test_check_fails_without_worker_reports(world):  # AC-001.11
    failing = {c["name"] for c in _checks(world)["checks"] if c["status"] == "fail"}
    assert "worker reports" in failing


def test_worker_checks_report_is_validated_and_stored(world):  # AC-001.11
    ok = {"sdlc_foundry_version": "6.0.0", "checks": [], "claude_credential_expires_at": None}
    assert world.client.post("/v1/workers/w1/checks", json=ok, headers=WORKER).status_code == 204
    bad_status = {**ok, "checks": [{"name": "x", "status": "maybe", "fix": None}]}
    assert (
        world.client.post("/v1/workers/w1/checks", json=bad_status, headers=WORKER).status_code
        == 422
    )
    long_fix = {**ok, "checks": [{"name": "x", "status": "fail", "fix": "f" * 201}]}
    assert (
        world.client.post("/v1/workers/w1/checks", json=long_fix, headers=WORKER).status_code == 422
    )
    no_version = {"checks": [], "claude_credential_expires_at": None}
    assert (
        world.client.post("/v1/workers/w1/checks", json=no_version, headers=WORKER).status_code
        == 422
    )
    assert world.client.post("/v1/workers/w1/checks", json=ok).status_code == 401


def test_ctl_check_exit_0_prints_all_checks_passed(world, ctl):  # AC-001.11
    _report_checks(world)
    code, out = ctl("check")
    assert code == 0
    assert out.splitlines()[-1] == "all checks passed"
    assert any(ln.startswith("ok    github app key") for ln in out.splitlines())


def test_ctl_check_exit_1_lists_failures_with_fix(world, ctl):  # AC-001.11
    world.gh.protected = False
    world.gh.scanning = False
    _report_checks(world)
    code, out = ctl("check")
    assert code == 1
    lines = out.splitlines()
    assert "all checks passed" not in out
    i = lines.index("fail  branch protection on main")
    assert lines[i + 1].startswith("      fix: ")
    j = lines.index("fail  secret scanning and push protection")
    assert lines[j + 1].startswith("      fix: ")
