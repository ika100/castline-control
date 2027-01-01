"""Admission decisions against a fake GitHub and a fake dispatcher."""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from castline_control import admission, freeze, keys
from castline_control.cplat import Cplat
from castline_control.github_app import GitHubApp, GitHubUnavailable
from castline_control.settings import Settings

AT = "2026-12-24T10:00:00Z"


def _support() -> Any:
    here = str(Path(__file__).resolve().parent.parent / "acceptance")
    if here not in sys.path:
        sys.path.insert(0, here)
    import acceptance_support

    return acceptance_support


@pytest.fixture(scope="module")
def pem() -> str:
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()


@pytest.fixture
def env(pem: str, tmp_path: Path) -> SimpleNamespace:
    s = _support()
    gh = s.FakeGitHub()
    dispatcher = s.FakeDispatcher()
    app = GitHubApp(
        gh.client(),
        s.APP_ID_ENV,
        pem,
        lambda: s.NOW,
        line_repo=s.LINE,
        runs_repo=s.STORE,
        system_repo=s.SYSTEM,
    )
    settings = Settings(
        castline_repos=s.LINE,
        cplat_runs_repo=s.STORE,
        castline_state_dir=tmp_path,
        _env_file=None,
    )
    return SimpleNamespace(
        s=s,
        gh=gh,
        dispatcher=dispatcher,
        app=app,
        cplat=Cplat(dispatcher, settings, lambda: "tok"),
        keys=keys.derive(pem),
    )


def decide(env: SimpleNamespace, request: dict[str, Any]) -> admission.Verdict:
    return admission.decide(request, env.app, env.cplat, env.keys)


def freeze_comment(env: SimpleNamespace, title: str, body: str) -> str:
    return freeze.freeze_comment(env.keys, env.s.LINE, 12, title, body, AT)


def test_forged_freeze_comment_does_not_count_and_is_not_the_frozen_text(env):
    # a correctly signed copy that another author posted: ignored; the label then shows
    # that a freeze existed, so the issue is held and declined, never admitted with its text
    forged = freeze_comment(env, "Evil", "Evil body")
    env.gh.add_comment(forged, app_id=999, login="mallory[bot]")
    env.gh.labels.add("castline-frozen")
    verdict = decide(env, env.s.issue_request(12))
    assert verdict.admit is False
    assert verdict.issue is None
    assert env.dispatcher.holds == [("issue-12", "issue edited after triage")]


def test_forged_signature_by_the_app_account_is_refused(env):
    good = freeze_comment(env, "Crash on start", "It crashes.\nSteps: run it.")
    env.gh.add_comment(good.replace('"issue":12', '"issue":13'))
    env.gh.labels.add("castline-frozen")
    assert decide(env, env.s.issue_request(12)).admit is False


def test_freeze_comment_of_another_issue_is_not_used(env):
    other = freeze.freeze_comment(env.keys, env.s.LINE, 99, "Evil", "Evil body", AT)
    env.gh.add_comment(other)
    verdict = decide(env, env.s.issue_request(12))
    assert verdict.admit is True
    assert "Evil body" not in verdict.issue.values()
    assert len(env.gh.posted_comments()) == 1


def test_label_applied_by_a_bot_declines(env):
    env.gh.roles["castline[bot]"] = "write"
    env.gh.triager = "castline[bot]"
    verdict = decide(env, env.s.issue_request(12))
    assert verdict.admit is False
    assert "not applied by a writer" in verdict.reason
    assert env.gh.posted_comments() == []
    assert env.dispatcher.calls == []


def test_missing_triaged_event_declines(env):
    env.gh.triager = "stranger"
    assert decide(env, env.s.issue_request(12)).admit is False


def test_cleared_hold_is_not_raised_again(env):
    env.gh.add_comment(freeze_comment(env, "Crash on start", "It crashes.\nSteps: run it."))
    env.gh.labels.add("castline-frozen")
    env.gh.issue["body"] = "edited"
    assert decide(env, env.s.issue_request(12)).admit is True
    assert len(env.dispatcher.holds) == 1
    held = [c for c in env.gh.posted_comments() if freeze.parse_held(env.keys, c["body"])]
    assert len(held) == 1
    # the owner clears the hold: the dispatcher forgets it, the text stays edited
    env.dispatcher.holds.clear()
    again = decide(env, env.s.issue_request(12))
    assert again.admit is True
    assert again.issue["body"] == "It crashes.\nSteps: run it."
    assert admission.sweep(env.s.LINE, env.app, env.cplat, env.keys) == []
    assert env.dispatcher.holds == []


def test_a_new_edit_after_a_cleared_hold_holds_again(env):
    env.gh.add_comment(freeze_comment(env, "Crash on start", "It crashes.\nSteps: run it."))
    env.gh.labels.add("castline-frozen")
    env.gh.issue["body"] = "first edit"
    decide(env, env.s.issue_request(12))
    env.gh.issue["body"] = "second edit"
    decide(env, env.s.issue_request(12))
    assert len(env.dispatcher.holds) == 2


def test_held_marker_by_a_stranger_does_not_suppress_the_hold(env):
    env.gh.add_comment(freeze_comment(env, "Crash on start", "It crashes.\nSteps: run it."))
    env.gh.labels.add("castline-frozen")
    env.gh.issue["body"] = "edited"
    sha = freeze.issue_sha256("Crash on start", "edited")
    env.gh.add_comment(freeze.held_marker(env.keys, env.s.LINE, 12, sha), app_id=None, login="x")
    decide(env, env.s.issue_request(12))
    assert len(env.dispatcher.holds) == 1


def test_freeze_older_than_the_triage_label_is_not_used(env):
    env.gh.add_comment(freeze_comment(env, "Old title", "Old body"))
    env.gh.comments[0]["created_at"] = "2026-12-24T08:00:00Z"  # before the 09:00 label event
    verdict = decide(env, env.s.issue_request(12))
    assert verdict.admit is True
    assert verdict.issue == {"title": "Crash on start", "body": "It crashes.\nSteps: run it."}


def test_too_long_issue_declines_without_freezing(env):
    env.gh.issue["body"] = "x" * 70000
    verdict = decide(env, env.s.issue_request(12))
    assert verdict.admit is False
    assert verdict.reason == "issue text too long to freeze"
    assert env.gh.posted_comments() == []


def test_none_body_freezes_as_empty(env):
    env.gh.issue["body"] = None
    verdict = decide(env, env.s.issue_request(12))
    assert verdict.issue == {"title": "Crash on start", "body": ""}


def test_missing_spec_and_building_spec(env):
    assert decide(env, env.s.spec_request("002-none")).admit is False
    env.gh.spec_status["001-foo"] = "building"
    assert decide(env, env.s.spec_request("001-foo")).admit is True


def test_unknown_kind_declines(env):
    assert decide(env, {"kind": "other", "repo": env.s.LINE}).admit is False


def test_github_down_raises_unavailable(env):
    env.gh.down = True
    with pytest.raises(GitHubUnavailable):
        decide(env, env.s.issue_request(12))


def test_sweep_ignores_pull_requests_and_unedited_issues(env):
    env.gh.add_comment(freeze_comment(env, "Crash on start", "It crashes.\nSteps: run it."))
    env.gh.labels.add("castline-frozen")
    assert admission.sweep(env.s.LINE, env.app, env.cplat, env.keys) == []
    assert env.dispatcher.holds == []


# ----- answers of the owner


def _frozen(env):
    env.gh.add_comment(freeze_comment(env, "Crash on start", "It crashes.\nSteps: run it."))
    env.gh.labels.add("castline-frozen")


def _record(env, question: str, text: str) -> None:
    admission.record_answer(env.s.LINE, 12, question, text, env.app, env.keys)


def test_answers_reach_the_next_claim_before_the_frozen_text(env):
    _frozen(env)
    _record(env, "Which colour?", "Blue")
    _record(env, "", "Use the second option")
    _record(env, "Which colour?", "Blue")  # sent twice: kept once
    verdict = decide(env, env.s.issue_request(12))
    assert verdict.admit is True
    assert verdict.issue["title"] == "Crash on start"
    body = verdict.issue["body"]
    assert body.count("Question: Which colour?\nAnswer: Blue") == 1
    assert body.index("Blue") < body.index("Answer: Use the second option")
    assert body.endswith("The issue's text:\n\nIt crashes.\nSteps: run it.")
    assert env.dispatcher.holds == []  # an answer is no edit


def test_forged_foreign_and_old_answers_do_not_count(env):
    _frozen(env)
    good = freeze.answer_comment(env.keys, env.s.LINE, 12, "q", "evil")
    env.gh.add_comment(good, app_id=None, login="mallory")
    env.gh.add_comment(good.replace('"issue":12', '"issue":13'))
    env.gh.add_comment(freeze.answer_comment(env.keys, env.s.LINE, 99, "q", "evil"))
    env.gh.add_comment(freeze.answer_comment(env.keys, env.s.LINE, 12, "q", "before the triage"))
    env.gh.comments[-1]["created_at"] = "2026-12-24T08:00:00Z"
    verdict = decide(env, env.s.issue_request(12))
    assert verdict.issue == {"title": "Crash on start", "body": "It crashes.\nSteps: run it."}


def test_an_issue_held_before_its_build_is_built_from_the_frozen_text_and_the_answer(env):
    _frozen(env)
    env.gh.issue["body"] = "edited"
    admission.sweep(env.s.LINE, env.app, env.cplat, env.keys)
    assert env.dispatcher.holds == [("issue-12", admission.HOLD_REASON)]
    assert admission.frozen_text_gone(env.s.LINE, 12, env.app, env.keys) is None
    _record(env, admission.HELD_QUESTION, "Build it as it was")
    env.dispatcher.holds.clear()  # what releasing the hold does
    admission.sweep(env.s.LINE, env.app, env.cplat, env.keys)
    verdict = decide(env, env.s.issue_request(12))
    assert env.dispatcher.holds == []  # the same edit holds nothing again
    assert "Answer: Build it as it was" in verdict.issue["body"]
    assert verdict.issue["body"].endswith("It crashes.\nSteps: run it.")


def test_frozen_text_gone_names_the_way_out(env):
    env.gh.labels.add("castline-frozen")
    reason = admission.frozen_text_gone(env.s.LINE, 12, env.app, env.keys)
    assert reason is not None
    assert "apply triaged again" in reason


# ----- a finished change of a held item


def _landing_hold(env) -> str | None:
    return admission.landing_hold(env.s.LINE, 12, env.app, env.cplat, env.keys)


def test_landing_hold_sees_an_edit_the_sweep_missed(env):
    _frozen(env)
    assert _landing_hold(env) is None
    env.gh.issue["body"] = "edited"
    env.dispatcher.need("hold", "issue edited after triage", 12)  # what the raised hold shows as
    assert _landing_hold(env) == "issue edited after triage"
    assert env.dispatcher.holds == [("issue-12", "issue edited after triage")]
    # the owner answered: the hold is gone, the same text holds nothing again
    env.dispatcher.needs.clear()
    assert _landing_hold(env) is None


def test_release_closed_clears_only_controls_holds_of_closed_issues():
    states = {12: "closed", 13: "open", 14: "closed"}

    def need(kind: str, number: int, reason: str, repo: str = "o/line") -> dict[str, Any]:
        return {"kind": kind, "reason": reason, "object": {"repo": repo, "issue": number}}

    class Gh:
        def control_token(self) -> str:
            return "t"

        def api(self, method: str, path: str, **_: Any) -> Any:
            number = int(path.rsplit("/", 1)[1])
            return SimpleNamespace(status_code=200, json=lambda: {"state": states[number]})

    released: list[str] = []
    edited = admission.HOLD_REASON
    cplat = SimpleNamespace(
        needs=lambda: {
            "items": [
                need("hold", 12, edited),
                need("hold", 13, edited),
                need("hold", 14, "held by a person"),
                need("escalation", 14, edited),
                need("hold", 12, edited, "x/y"),
            ]
        },
        release=released.append,
    )
    assert admission.release_closed("o/line", Gh(), cplat) == [12]  # type: ignore[arg-type]
    assert released == ["issue-12"]
