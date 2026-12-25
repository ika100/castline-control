"""Read-only smoke test of the owner API (runs in every environment, creates nothing)."""

from __future__ import annotations

import json
import urllib.error
import urllib.request

import pytest


@pytest.mark.smoke
def test_status_without_sign_in_is_refused(smoke_base_url: str) -> None:
    try:
        urllib.request.urlopen(smoke_base_url + "/v1/status", timeout=10)  # noqa: S310
    except urllib.error.HTTPError as err:
        assert err.code == 401
        assert json.load(err)["detail"]["code"] == "github_signin_missing"
    else:
        pytest.fail("GET /v1/status answered 2xx without a token")
