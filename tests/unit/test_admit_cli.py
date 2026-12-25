"""castline-admit: stdin JSON in, one JSON object out, exit 0 on every failure."""

from __future__ import annotations

import io
import json
from typing import Any

from castline_control import admission, admit_cli
from castline_control.cplat import CplatError
from castline_control.github_app import GitHubUnavailable


def run(raw: str, monkeypatch: Any, decide: Any = None, services: Any = lambda: (None, None, None)):
    if decide is not None:
        monkeypatch.setattr(admission, "decide", decide)
    out = io.StringIO()
    code = admit_cli.main([], stdin=io.StringIO(raw), stdout=out, services=services)
    assert code == 0
    lines = out.getvalue().splitlines()
    assert len(lines) == 1
    return json.loads(lines[0])


def test_admit_with_issue(monkeypatch):
    verdict = admission.Verdict(True, value="v1", issue={"title": "t", "body": "b"})
    got = run('{"kind": "fix"}', monkeypatch, lambda *a: verdict)
    assert got == {"admit": True, "value": "v1", "issue": {"title": "t", "body": "b"}}


def test_admit_without_issue_has_no_issue_key(monkeypatch):
    got = run('{"kind": "ship"}', monkeypatch, lambda *a: admission.Verdict(True, value="v2"))
    assert got == {"admit": True, "value": "v2"}


def test_decline_carries_reason(monkeypatch):
    got = run("{}", monkeypatch, lambda *a: admission.Verdict(False, reason="nope"))
    assert got == {"admit": False, "reason": "nope"}


def test_github_failure_declines(monkeypatch):
    def boom(*a):
        raise GitHubUnavailable("down")

    assert run("{}", monkeypatch, boom) == {"admit": False, "reason": "github unavailable"}


def test_dispatcher_failure_declines(monkeypatch):
    def boom(*a):
        raise CplatError("hold failed", 1)

    assert run("{}", monkeypatch, boom) == {"admit": False, "reason": "dispatcher unavailable"}


def test_bad_input_declines(monkeypatch):
    for raw in ("", "not json", "[1]"):
        assert run(raw, monkeypatch) == {"admit": False, "reason": "invalid admission request"}


def test_missing_configuration_declines(monkeypatch):
    def broken():
        raise ValueError("no key")

    got = run("{}", monkeypatch, services=broken)
    assert got == {"admit": False, "reason": "castline-admit is not configured"}
