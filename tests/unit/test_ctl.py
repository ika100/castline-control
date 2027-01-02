"""Unit tests of castline-ctl against httpx.MockTransport."""

from __future__ import annotations

import io
import json
import sys
from typing import Any

import httpx
import pytest

from castline_control import ctl

ITEM = "owner/repo#14"

STATUS: dict[str, Any] = {
    "schema": 2,
    "auth_mode": "api-key",
    "start_holds": [],
    "plan_usage": None,
    "line_state": "running",
    "slots": [
        {"state": "idle", "claim_id": None, "item_id": None, "since": None},
        {
            "state": "building",
            "claim_id": "issue-12.1-5f2a9c1e",
            "item_id": "owner/repo#12",
            "since": "2026-12-24T10:00:00Z",
            "lease_expires_at": "2026-12-24T13:00:00Z",
            "worker_id": "castline-worker-1",
        },
    ],
    "needs": [
        {
            "kind": "escalation",
            "item_id": ITEM,
            "reason": "spec is ambiguous",
            "since": "2026-12-24T09:00:00Z",
            "waits_for_answer": True,
        },
        {
            "kind": "budget",
            "item_id": None,
            "reason": "daily budget reached",
            "since": "2026-12-24T09:30:00Z",
            "waits_for_answer": False,
        },
    ],
    "budget": {
        "daily_usd": 20.0,
        "used_usd": 3.2,
        "usage_unknown": True,
        "resets_at": "2026-12-25T00:00:00Z",
        "reached": True,
    },
    "credentials": [
        {
            "name": "claude credential (castline-worker-1)",
            "expires_at": "2027-01-02T00:00:00Z",
            "expiry_unknown": False,
        },
        {"name": "claude credential (control)", "expires_at": None, "expiry_unknown": True},
    ],
}


@pytest.fixture(autouse=True)
def _env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CASTLINE_CONTROL_URL", "http://control.test")
    monkeypatch.setenv("CASTLINE_GITHUB_TOKEN", "tok")


def run(
    argv: list[str], response: httpx.Response | Exception, capsys: pytest.CaptureFixture[str]
) -> tuple[int, str, str, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if isinstance(response, Exception):
            raise response
        return response

    code = ctl.main(argv, transport=httpx.MockTransport(handler))
    out = capsys.readouterr()
    return code, out.out, out.err, seen


def test_status_text_matches_the_design_example(capsys: pytest.CaptureFixture[str]) -> None:
    code, out, _, seen = run(["status"], httpx.Response(200, json=STATUS), capsys)
    assert code == 0
    assert out == (
        "line: running\n"
        "claude auth: api-key\n"
        "slot 1: idle\n"
        "slot 2: building owner/repo#12 since 2026-12-24T10:00:00Z "
        "(lease until 13:00:00Z, worker castline-worker-1)\n"
        "needs:\n"
        f"  escalation {ITEM}: spec is ambiguous (since 2026-12-24T09:00:00Z; "
        f"answer: castline answer {ITEM} <text>)\n"
        "  budget: daily budget reached (since 2026-12-24T09:30:00Z)\n"
        "holds: none\n"
        "budget: $3.20 of $20.00 today, resets 2026-12-25T00:00:00Z, "
        "the cost of some work was not reported, reached\n"
        "credentials:\n"
        "  claude credential (castline-worker-1): expires 2027-01-02T00:00:00Z\n"
        "  claude credential (control): expiry unknown\n"
    )
    assert str(seen[0].url) == "http://control.test/v1/status"
    assert seen[0].headers["authorization"] == "Bearer tok"


def test_status_text_names_a_lost_worker(capsys: pytest.CaptureFixture[str]) -> None:
    slots = [STATUS["slots"][0], {**STATUS["slots"][1], "worker_lost": True}]
    _, out, _, _ = run(["status"], httpx.Response(200, json={**STATUS, "slots": slots}), capsys)
    assert (
        "slot 2: waiting owner/repo#12: its worker castline-worker-1 is gone; "
        "handed out again after 13:00:00Z\n"
    ) in out


def test_status_text_with_nothing_to_show(capsys: pytest.CaptureFixture[str]) -> None:
    doc = {
        **STATUS,
        "needs": [],
        "credentials": [],
        "budget": {**STATUS["budget"], "usage_unknown": False, "reached": False},
    }
    code, out, _, _ = run(["status"], httpx.Response(200, json=doc), capsys)
    assert code == 0
    lines = out.splitlines()
    assert "needs: none" in lines
    assert "credentials: none" in lines
    assert lines[-2] == "budget: $3.20 of $20.00 today, resets 2026-12-25T00:00:00Z"


PLAN_USAGE: dict[str, Any] = {
    "source": "reading",
    "age_minutes": 4,
    "five_hour": {"used_percent": 83.0, "stop_percent": 80.0, "resets_at": "2026-12-24T15:45:00Z"},
    "week": {
        "used_percent": 41.0,
        "pace_percent": 46.0,
        "target_percent": 92.0,
        "resets_at": "2026-12-28T00:00:00Z",
    },
}


def _subscription(**changes: Any) -> dict[str, Any]:
    return {**STATUS, "auth_mode": "subscription", "budget": None, **changes}


def _usage_line(doc: dict[str, Any], capsys: pytest.CaptureFixture[str]) -> tuple[str, str]:
    _, out, _, _ = run(["status"], httpx.Response(200, json=doc), capsys)
    found = [ln for ln in out.splitlines() if ln.startswith("plan usage:")]
    assert len(found) == 1, out
    return found[0], out


def test_subscription_status_prints_plan_usage_and_no_dollar(
    capsys: pytest.CaptureFixture[str],
) -> None:
    line, out = _usage_line(_subscription(plan_usage=PLAN_USAGE), capsys)
    assert line == (
        "plan usage: 5h 83 % (stop 80 %, resets 15:45 UTC), "
        "week 41 % (pace 46 %, target 92 %, resets Mon 00:00 UTC), reading 4 min old"
    )
    assert out.splitlines()[1] == "claude auth: subscription"
    assert not any(ln.startswith("budget:") for ln in out.splitlines())
    assert "$" not in out


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({"source": "estimate", "age_minutes": 40}, "estimate from a reading 40 min old"),
        ({"source": "usage-limit message", "age_minutes": 3}, "usage-limit message 3 min old"),
        ({"source": "usage-limit message", "age_minutes": None}, "usage-limit message"),
        ({"source": "unknown", "age_minutes": None}, "no reading yet"),
    ],
)
def test_plan_usage_age_part_follows_the_source(
    changes: dict[str, Any], expected: str, capsys: pytest.CaptureFixture[str]
) -> None:
    line, out = _usage_line(_subscription(plan_usage={**PLAN_USAGE, **changes}), capsys)
    assert line.endswith(f", {expected}")
    assert "$" not in out


def test_plan_usage_null_percents_print_a_question_mark_and_null_parts_are_left_out(
    capsys: pytest.CaptureFixture[str],
) -> None:
    usage = {
        "source": "unknown",
        "age_minutes": None,
        "five_hour": {"used_percent": None, "stop_percent": 80.0, "resets_at": None},
        "week": {
            "used_percent": None,
            "pace_percent": None,
            "target_percent": 92.0,
            "resets_at": None,
        },
    }
    line, _ = _usage_line(_subscription(plan_usage=usage), capsys)
    assert line == "plan usage: 5h ? % (stop 80 %), week ? % (target 92 %), no reading yet"
    assert "pace" not in line


def test_subscription_without_plan_usage_says_why(capsys: pytest.CaptureFixture[str]) -> None:
    line, out = _usage_line(_subscription(plan_usage=None), capsys)
    assert line == "plan usage: not available (the line repo's budget is not mode plan)"
    assert "$" not in out


def test_subscription_ignores_a_stray_budget_object(capsys: pytest.CaptureFixture[str]) -> None:
    _, out = _usage_line(_subscription(plan_usage=PLAN_USAGE, budget=STATUS["budget"]), capsys)
    assert "$" not in out


def test_no_auth_mode_says_so_and_prints_no_usage_line(
    capsys: pytest.CaptureFixture[str],
) -> None:
    doc = {**STATUS, "auth_mode": None, "budget": None}
    _, out, _, _ = run(["status"], httpx.Response(200, json=doc), capsys)
    assert out.splitlines()[1] == "claude auth: not set (run castline check)"
    assert "usage:" not in out
    assert not any(ln.startswith("budget:") for ln in out.splitlines())
    assert "$" not in out


def test_api_key_with_a_null_budget_prints_no_budget_line(
    capsys: pytest.CaptureFixture[str],
) -> None:
    code, out, _, _ = run(["status"], httpx.Response(200, json={**STATUS, "budget": None}), capsys)
    assert code == 0
    assert not any(ln.startswith("budget:") for ln in out.splitlines())
    assert "plan usage:" not in out


def test_holds_print_reason_and_until(capsys: pytest.CaptureFixture[str]) -> None:
    holds = [
        {"reason": "plan window 83 % >= 80 %", "until": "2026-12-24T15:45:00Z"},
        {"reason": "paused", "until": None},
    ]
    _, out, _, _ = run(
        ["status"], httpx.Response(200, json=_subscription(start_holds=holds)), capsys
    )
    lines = out.splitlines()
    assert lines[lines.index("holds:") + 1 :][:2] == [
        "  plan window 83 % >= 80 % (until Thu 15:45 UTC)",
        "  paused",
    ]
    assert "holds: none" not in lines


def test_status_json_prints_document_as_received(capsys: pytest.CaptureFixture[str]) -> None:
    code, out, _, _ = run(["status", "--json"], httpx.Response(200, json=STATUS), capsys)
    assert code == 0
    assert json.loads(out) == STATUS


def test_pause_and_resume_print_line_state(capsys: pytest.CaptureFixture[str]) -> None:
    reply = httpx.Response(200, json={"line_state": "paused, drained"})
    code, out, _, seen = run(["pause"], reply, capsys)
    assert (code, out) == (0, "line: paused, drained\n")
    assert (seen[0].method, seen[0].url.path) == ("POST", "/v1/line/pause")
    reply = httpx.Response(200, json={"line_state": "running"})
    code, out, _, seen = run(["resume"], reply, capsys)
    assert (code, out) == (0, "line: running\n")
    assert seen[0].url.path == "/v1/line/resume"


def test_answer_encodes_item_and_prints_it(capsys: pytest.CaptureFixture[str]) -> None:
    reply = httpx.Response(200, json={"item_id": ITEM, "state": "answered"})
    code, out, _, seen = run(["answer", ITEM, "go ahead"], reply, capsys)
    assert (code, out) == (0, f"answered: {ITEM}\n")
    assert seen[0].url.raw_path == b"/v1/items/owner%2Frepo%2314/answer"
    assert json.loads(seen[0].content) == {"text": "go ahead"}


def test_check_all_passing_exits_0(capsys: pytest.CaptureFixture[str]) -> None:
    doc = {"passed": True, "checks": [{"name": "github app key", "status": "ok", "fix": None}]}
    code, out, _, _ = run(["check"], httpx.Response(200, json=doc), capsys)
    assert code == 0
    assert out == "ok    github app key\nall checks passed\n"


def test_check_failing_lists_fix_and_exits_1(capsys: pytest.CaptureFixture[str]) -> None:
    doc = {
        "passed": False,
        "checks": [
            {"name": "github app key", "status": "ok", "fix": None},
            {"name": "run store private", "status": "fail", "fix": "make o/store private"},
        ],
    }
    code, out, _, _ = run(["check"], httpx.Response(200, json=doc), capsys)
    assert code == 1
    assert out == (
        "ok    github app key\nfail  run store private\n      fix: make o/store private\n"
    )


@pytest.mark.parametrize(
    ("status", "message"),
    [
        (401, "GitHub sign-in missing"),
        (403, "bob lacks admin rights on o/system"),
        (404, "unknown item o/r#1"),
        (409, "item o/r#1 is ready, it waits for no answer"),
    ],
)
def test_refusals_print_the_message_and_exit_2(
    status: int, message: str, capsys: pytest.CaptureFixture[str]
) -> None:
    body = {"detail": {"code": "x", "message": message}}
    code, out, err, _ = run(["status"], httpx.Response(status, json=body), capsys)
    assert code == 2
    assert out == ""
    assert err == message + "\n"


def test_refusal_without_a_detail_body_still_exits_2(capsys: pytest.CaptureFixture[str]) -> None:
    code, _, err, _ = run(["status"], httpx.Response(403, text="nope"), capsys)
    assert code == 2
    assert "403" in err


@pytest.mark.parametrize("status", [400, 422, 500, 503])
def test_unlisted_status_exits_3(status: int, capsys: pytest.CaptureFixture[str]) -> None:
    code, _, err, _ = run(["status"], httpx.Response(status, text="boom"), capsys)
    assert code == 3
    assert err == "control answered unexpectedly; retrying\n"


def test_non_json_success_exits_3(capsys: pytest.CaptureFixture[str]) -> None:
    code, _, err, _ = run(["status"], httpx.Response(200, text="<html>"), capsys)
    assert code == 3
    assert "unexpectedly" in err


@pytest.mark.parametrize(
    "error", [httpx.ReadTimeout("slow"), httpx.ConnectError("refused")], ids=["timeout", "connect"]
)
def test_timeout_and_connection_error_exit_3(
    error: Exception, capsys: pytest.CaptureFixture[str]
) -> None:
    code, _, err, _ = run(["status"], error, capsys)
    assert code == 3
    assert err == "control did not answer within 10 s\n"


def test_without_token_no_authorization_header_is_sent(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("CASTLINE_GITHUB_TOKEN")
    _, _, _, seen = run(["status"], httpx.Response(401, json={"detail": {"message": "m"}}), capsys)
    assert "authorization" not in seen[0].headers


def test_default_url_is_localhost_8080(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("CASTLINE_CONTROL_URL")
    _, _, _, seen = run(["status", "--json"], httpx.Response(200, json=STATUS), capsys)
    assert str(seen[0].url) == "http://localhost:8080/v1/status"


class _Stdin(io.StringIO):
    def isatty(self) -> bool:
        return False


def test_answer_reads_token_and_text_from_stdin(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The host command sends line 1 the token, the rest the answer text, never as arguments."""
    monkeypatch.delenv("CASTLINE_GITHUB_TOKEN")
    monkeypatch.setattr(sys, "stdin", _Stdin("stdin-tok\nfirst line\nsecond line"))
    response = httpx.Response(200, json={"item_id": "o/r#1", "state": "answered"})
    code, out, _, seen = run(["answer", "o/r#1"], response, capsys)
    assert code == 0
    assert out == "answered: o/r#1\n"
    assert seen[0].headers["authorization"] == "Bearer stdin-tok"
    assert json.loads(seen[0].content) == {"text": "first line\nsecond line"}


def test_status_takes_the_token_from_stdin(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("CASTLINE_GITHUB_TOKEN")
    monkeypatch.setattr(sys, "stdin", _Stdin("stdin-tok\n"))
    _, _, _, seen = run(["status", "--json"], httpx.Response(200, json=STATUS), capsys)
    assert seen[0].headers["authorization"] == "Bearer stdin-tok"


def test_answer_without_text_anywhere_is_a_usage_error(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(sys, "stdin", _Stdin("tok\n"))
    code, _, err, seen = run(["answer", "o/r#1"], httpx.Response(200, json={}), capsys)
    assert code == 2
    assert "empty" in err
    assert seen == []
