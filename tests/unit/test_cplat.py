"""Cplat wrappers: argv, deadline, env and exit mapping against a fake runner."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from castline_control.cplat import Cplat, CplatError
from castline_control.runner import Result
from castline_control.settings import Settings

CLONE = "/state/clones/acme__line"


class FakeRunner:
    def __init__(self, *results: Result) -> None:
        self.results = list(results)
        self.calls: list[dict[str, Any]] = []

    def run(self, args: Any, **kw: Any) -> Result:
        self.calls.append({"args": list(args), **kw})
        return self.results.pop(0) if self.results else Result(0, "", "")


def make(*results: Result) -> tuple[Cplat, FakeRunner]:
    settings = Settings(
        castline_repos="acme/line",
        cplat_runs_repo="acme/runs",
        castline_state_dir=Path("/state"),
        _env_file=None,
    )
    runner = FakeRunner(*results)
    return Cplat(runner, settings, lambda: "ghs_tok"), runner


def test_claim_argv_deadline_env_and_raw_stdout():
    raw = '{ "claim_id":  "issue-12.1-5f2a9c1e", "repo": "acme/line" }\n'
    c, r = make(Result(0, raw, ""))
    res = c.claim()
    call = r.calls[0]
    assert call["args"] == [
        "cplat", "dispatch", "claim", "--lease", "180", "--admit", "castline-admit",
        "--repo", CLONE,
    ]  # fmt: skip
    assert call["timeout"] == 600
    assert not call["detach_on_timeout"]
    assert res.raw == raw
    assert res.claim_id == "issue-12.1-5f2a9c1e"
    env = call["env"]
    assert env["GH_TOKEN"] == "ghs_tok"
    assert env["CPLAT_RUNS_REPO"] == "acme/runs"
    assert env["XDG_STATE_HOME"] == "/state/xdg-state"
    assert env["TZ"] == "UTC"
    assert env["GIT_CONFIG_COUNT"] == "1"
    assert env["GIT_CONFIG_KEY_0"] == "credential.https://github.com.helper"
    assert env["GIT_CONFIG_VALUE_0"] == "!gh auth git-credential"


def test_claim_null_has_reason_and_no_id():
    c, _ = make(Result(0, json.dumps({"schema": 1, "claim": None, "reason": "none ready"}), ""))
    res = c.claim()
    assert res.claim_id is None
    assert res.reason == "none ready"


def test_claim_failure_uses_error_line():
    c, _ = make(Result(1, "", "warn\nERROR: premise check failed\n"))
    with pytest.raises(CplatError) as e:
        c.claim()
    assert e.value.message == "premise check failed"
    assert e.value.returncode == 1


def test_claim_deadline_and_bad_json():
    c, _ = make(Result(None, "", ""), Result(0, "not json", ""), Result(0, "[]", ""))
    with pytest.raises(CplatError, match="did not finish within 600 s"):
        c.claim()
    with pytest.raises(CplatError, match="no JSON"):
        c.claim()
    with pytest.raises(CplatError, match="no JSON"):
        c.claim()


def test_deadline_says_what_the_command_was_doing():
    wait = "GitHub rate limit (graphql): waiting until 11:16 UTC"
    c, _ = make(Result(None, "partial out\n", f"first\n{wait}\n\n"), Result(None, "x" * 900, ""))
    with pytest.raises(CplatError) as e:
        c.claim()
    late = "the claim command did not finish within 600 s"
    assert e.value.message == f"{late}; its last line: {wait}"
    with pytest.raises(CplatError) as e:
        c.claim()
    assert e.value.message.endswith(": " + "x" * 300)


@pytest.mark.parametrize(
    ("result", "outcome", "message"),
    [
        (Result(0, "reported\n", ""), "reported", ""),
        (Result(0, "already reported: landed\n", ""), "already reported", ""),
        (Result(3, "", "stale\n"), "stale", ""),
        (Result(1, "", "ERROR: unknown claim x\n"), "not_held", "unknown claim x"),
        (
            Result(1, "", "ERROR: admission value of x does not match\n"),
            "not_held",
            "admission value of x does not match",
        ),
        (Result(1, "", "ERROR: head is off the branch\n"), "refused", "head is off the branch"),
        (Result(None, "", ""), "running", "the report is still running; retry"),
    ],
)
def test_report_exit_mapping(result, outcome, message):
    c, r = make(result)
    res = c.report(Path("/state/outcomes/x.json"))
    assert (res.outcome, res.message) == (outcome, message)
    call = r.calls[0]
    assert call["args"] == [
        "cplat", "dispatch", "report-claim", "/state/outcomes/x.json", "--repo", CLONE,
    ]  # fmt: skip
    assert call["timeout"] == 110
    assert call["detach_on_timeout"] is True


def test_report_other_exit_raises():
    c, _ = make(Result(2, "", "ERROR: boom\n"))
    with pytest.raises(CplatError) as e:
        c.report(Path("/x.json"))
    assert (e.value.message, e.value.returncode) == ("boom", 2)


def test_status_and_needs():
    c, r = make(Result(0, '{"schema": 1}', ""), Result(0, '{"items": []}', ""))
    assert c.status() == {"schema": 1}
    assert c.needs() == {"items": []}
    assert r.calls[0]["args"] == ["cplat", "dispatch", "status", "--json", "--repo", CLONE]
    assert r.calls[0]["timeout"] == 30
    assert r.calls[1]["args"] == ["cplat", "needs", "--json"]
    assert r.calls[1]["cwd"] == Path(CLONE)
    assert r.calls[1]["timeout"] == 30


def test_status_failure_raises():
    c, _ = make(Result(1, "", "ERROR: dispatch state unreadable\n"))
    with pytest.raises(CplatError, match="dispatch state unreadable"):
        c.status()


def test_pause_is_drain_and_resume():
    c, r = make()
    c.pause_drain()
    c.resume()
    assert r.calls[0]["args"] == ["cplat", "dispatch", "pause", "--drain", "--repo", CLONE]
    assert r.calls[1]["args"] == ["cplat", "dispatch", "resume", "--repo", CLONE]
    assert [x["timeout"] for x in r.calls] == [30, 30]


def test_pause_failure_raises():
    c, _ = make(Result(1, "", "ERROR: nope\n"))
    with pytest.raises(CplatError):
        c.pause_drain()


def test_answer_argv_deadline_and_mapping():
    c, r = make(Result(0, "answered\n", ""), Result(None, "", ""), Result(1, "", "ERROR: no\n"))
    assert c.answer("#14", "yes") is True
    assert c.answer("spec-003", "go") is False
    with pytest.raises(CplatError, match="no"):
        c.answer("#14", "x")
    assert r.calls[0]["args"] == [
        "cplat", "dispatch", "answer", "#14", "--answer", "yes", "--repo", CLONE,
    ]  # fmt: skip
    assert r.calls[0]["timeout"] == 120
    assert r.calls[0]["detach_on_timeout"] is True


def test_hold_and_notify_once():
    c, r = make()
    c.hold("issue-12", "issue edited after triage")
    c.notify_once(Path("/state/clones/acme__sys"))
    assert r.calls[0]["args"] == [
        "cplat", "dispatch", "hold", "issue-12", "--reason", "issue edited after triage",
        "--repo", CLONE,
    ]  # fmt: skip
    notify = ["cplat", "notify", "--once", "--repo-dir", "/state/clones/acme__sys"]
    assert r.calls[1]["args"] == notify


def test_notify_failure_raises():
    c, _ = make(Result(1, "", "ERROR: no channel\n"))
    with pytest.raises(CplatError):
        c.notify_once(Path("/x"))


_BOTH = {"ANTHROPIC_API_KEY": "inherited-k", "CLAUDE_CODE_OAUTH_TOKEN": "inherited-t"}


def _env(**kw: Any) -> dict[str, str]:
    from castline_control.cplat import call_env

    both = {"anthropic_api_key": "k", "claude_code_oauth_token": "t"}
    settings = Settings(castline_repos="acme/line", _env_file=None, **both, **kw)
    return call_env(settings, "tok", dict(_BOTH))


def test_call_env_api_key_mode_carries_only_the_api_key():
    env = _env(castline_claude_auth="api-key")
    assert env["ANTHROPIC_API_KEY"] == "k"
    assert "CLAUDE_CODE_OAUTH_TOKEN" not in env


def test_call_env_subscription_mode_carries_only_the_oauth_token():
    env = _env(castline_claude_auth="subscription")
    assert env["CLAUDE_CODE_OAUTH_TOKEN"] == "t"
    assert "ANTHROPIC_API_KEY" not in env


def test_call_env_without_a_mode_carries_neither():
    env = _env()
    assert "ANTHROPIC_API_KEY" not in env
    assert "CLAUDE_CODE_OAUTH_TOKEN" not in env
