"""Freeze and held-marker comments: format, signature, limits."""

from __future__ import annotations

import base64
import json
import re

import pytest

from castline_control import freeze, keys

KEYS = keys.derive("pem-one")
OTHER = keys.derive("pem-two")
AT = "2026-12-24T10:00:00Z"


def test_roundtrip_keeps_text_exactly():
    text = freeze.freeze_comment(KEYS, "acme/line", 7, "T\u00e4", "line1\nline2", AT)
    frozen = freeze.parse_freeze(KEYS, text)
    assert frozen is not None
    assert (frozen.repo, frozen.issue, frozen.title, frozen.body) == (
        "acme/line",
        7,
        "T\u00e4",
        "line1\nline2",
    )
    assert frozen.sha256 == freeze.issue_sha256("T\u00e4", "line1\nline2")
    assert frozen.frozen_at == AT
    assert text.splitlines()[0].startswith("Castline froze this issue's text")


def test_issue_sha256_joins_title_and_body_with_newline():
    assert freeze.issue_sha256("a", "b") != freeze.issue_sha256("a\n", "b")
    assert freeze.issue_sha256("a", "b") == freeze.issue_sha256("a", "b")


def test_signature_from_another_key_is_refused():
    text = freeze.freeze_comment(OTHER, "acme/line", 7, "t", "b", AT)
    assert freeze.parse_freeze(KEYS, text) is None


def test_edited_field_breaks_the_signature():
    text = freeze.freeze_comment(KEYS, "acme/line", 7, "t", "b", AT)
    assert freeze.parse_freeze(KEYS, text.replace('"issue":7', '"issue":8')) is None
    forged_body = base64.b64encode(b"evil").decode()
    swapped = re.sub(r'"body_b64":"[^"]*"', f'"body_b64":"{forged_body}"', text)
    assert freeze.parse_freeze(KEYS, swapped) is None


def test_consistent_sha_is_required_even_with_a_valid_signature():
    payload = {
        "v": 1,
        "repo": "acme/line",
        "issue": 7,
        "title_b64": base64.b64encode(b"t").decode(),
        "body_b64": base64.b64encode(b"b").decode(),
        "sha256": "0" * 64,
        "frozen_at": AT,
    }
    sig = freeze._sign(KEYS, payload)
    comment = f"<!-- castline-freeze {json.dumps({**payload, 'sig': sig})} -->"
    assert freeze.parse_freeze(KEYS, comment) is None


@pytest.mark.parametrize(
    "text",
    ["", "plain comment", "<!-- castline-freeze {not json} -->", "<!-- castline-freeze [] -->"],
)
def test_malformed_comments_parse_to_none(text):
    assert freeze.parse_freeze(KEYS, text) is None
    assert freeze.parse_held(KEYS, text) is None


def test_too_long_text_is_refused():
    with pytest.raises(freeze.FreezeTooLong, match="too long to freeze"):
        freeze.freeze_comment(KEYS, "acme/line", 7, "t", "x" * 60000, AT)


def test_comment_at_the_limit_fits():
    text = freeze.freeze_comment(KEYS, "acme/line", 7, "t", "x" * 40000, AT)
    assert len(text) <= freeze.MAX_COMMENT


def test_held_marker_roundtrip_and_scope():
    sha = freeze.issue_sha256("t", "b")
    text = freeze.held_marker(KEYS, "acme/line", 7, sha, AT)
    assert "edited after triage" in text
    assert freeze.parse_held(KEYS, text) == sha
    assert freeze.parse_held(KEYS, text, repo="acme/line", number=7) == sha
    assert freeze.parse_held(KEYS, text, repo="acme/other") is None
    assert freeze.parse_held(KEYS, text, number=8) is None
    assert freeze.parse_held(OTHER, text) is None
    assert freeze.parse_held(KEYS, text.replace(sha, "1" * 64)) is None


def test_a_freeze_comment_is_no_held_marker():
    text = freeze.freeze_comment(KEYS, "acme/line", 7, "t", "b", AT)
    assert freeze.parse_held(KEYS, text) is None
