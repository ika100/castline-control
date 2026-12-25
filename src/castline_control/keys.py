"""Admission and freeze keys derived from the GitHub App key; admission values recomputed."""

from __future__ import annotations

import hashlib
import hmac
import re
from dataclasses import dataclass

_ADMISSION_LABEL = "castline-admission-v1"
_FREEZE_LABEL = "castline-freeze-v1"
_CLAIM = re.compile(r"(?P<item>(?:issue|spec)-\d+)\.\d+-[0-9a-f]{8}")


@dataclass(frozen=True)
class Keys:
    admission: bytes
    freeze: bytes


def derive(pem: str) -> Keys:
    """`K = HMAC-SHA256(sha256(pem), label)` for the admission and the freeze key."""
    root = hashlib.sha256(pem.encode()).digest()
    return Keys(
        admission=hmac.new(root, _ADMISSION_LABEL.encode(), hashlib.sha256).digest(),
        freeze=hmac.new(root, _FREEZE_LABEL.encode(), hashlib.sha256).digest(),
    )


def admission_value(keys: Keys, repo: str, item_key: str) -> str:
    message = f"{_ADMISSION_LABEL}\n{repo}\n{item_key}".encode()
    return hmac.new(keys.admission, message, hashlib.sha256).hexdigest()


def item_key_of_claim(claim_id: str) -> str | None:
    """`issue-12.3-5f2a9c1e` -> `issue-12`; None when the id has another form."""
    match = _CLAIM.fullmatch(claim_id)
    return match.group("item") if match else None


def same(a: str | None, b: str | None) -> bool:
    """Constant-time equality; a missing value is never equal to anything."""
    if a is None or b is None:
        return False
    return hmac.compare_digest(a.encode(), b.encode())
