"""Admission keys and values (AC-001.5)."""

import hashlib
import hmac

from castline_control import keys

PEM = "-----BEGIN PRIVATE KEY-----\nabc\n-----END PRIVATE KEY-----\n"


def test_derive_vectors() -> None:
    root = hashlib.sha256(PEM.encode()).digest()
    k = keys.derive(PEM)
    assert k.admission == hmac.new(root, b"castline-admission-v1", hashlib.sha256).digest()
    assert k.freeze == hmac.new(root, b"castline-freeze-v1", hashlib.sha256).digest()
    assert k.admission != k.freeze
    assert keys.derive(PEM + "x").admission != k.admission


def test_admission_value_vector() -> None:
    k = keys.derive(PEM)
    expected = hmac.new(
        k.admission, b"castline-admission-v1\nika100/line\nissue-12", hashlib.sha256
    ).hexdigest()
    assert keys.admission_value(k, "ika100/line", "issue-12") == expected
    assert len(expected) == 64
    assert keys.admission_value(k, "ika100/line", "issue-13") != expected
    assert keys.admission_value(k, "ika100/other", "issue-12") != expected


def test_item_key_of_claim() -> None:
    assert keys.item_key_of_claim("issue-12.3-5f2a9c1e") == "issue-12"
    assert keys.item_key_of_claim("spec-001.1-0a0b0c0d") == "spec-001"
    for bad in ("garbage", "issue-12-5f2a9c1e", "issue-12.3-5F2A9C1E", "issue-x.3-5f2a9c1e", ""):
        assert keys.item_key_of_claim(bad) is None


def test_same() -> None:
    assert keys.same("abc", "abc")
    assert not keys.same("abc", "abd")
    assert not keys.same("abc", None)
    assert not keys.same(None, "abc")
    assert not keys.same(None, None)
