"""Acceptance tests AC-002.7: the install check follows the Claude auth mode (rows, fixes, exit codes)."""

# ruff: noqa: E501
from __future__ import annotations

import pytest
from acceptance_support import LINE
from usage_support import (
    PlanDispatcher,
    Strict,
    api_world,
    build_or_fail,
    check_doc,
    checks,
    plan_doc,
    report_checks,
    sub_world,
)

SUB_FIX = (
    "set budget to {mode: plan} without usd_per_day, usd_per_month and tokens_per_day "
    f"in .platform/dispatch.yml of {LINE}"
)
API_FIX = (
    f"set budget to {{mode: cost, usd_per_day: 20}} in .platform/dispatch.yml of {LINE}, "
    "or re-run the install with its value"
)


@pytest.fixture
def world(build_world):
    """The world of the `ctl` fixture: a subscription install."""
    return sub_world(build_world)


def _failing(world):
    return Strict({name: c for name, c in checks(world).items() if c["status"] == "fail"})


def test_a_subscription_without_a_daily_budget_passes_every_check(world):  # AC-002.7
    report_checks(world)
    doc = check_doc(world)
    assert doc["passed"] is True, doc
    names = [c["name"] for c in doc["checks"]]
    assert names[0] == "claude auth mode"
    for expected in ("claude credential (control)", "budget policy", "github app key"):
        assert expected in names
    assert "daily budget setting" not in names
    assert all(c["status"] == "ok" for c in doc["checks"])


def test_an_api_key_install_checks_the_daily_budget_setting_and_the_policy(build_world):  # AC-002.7
    world = api_world(build_world)
    report_checks(world)
    doc = check_doc(world)
    assert doc["passed"] is True, doc
    names = [c["name"] for c in doc["checks"]]
    assert names[0] == "claude auth mode"
    for expected in ("daily budget setting", "budget policy", "claude credential (control)"):
        assert expected in names
    assert all(c["status"] == "ok" for c in doc["checks"])


@pytest.mark.parametrize("value", [None, "oauth"])
def test_a_missing_or_unknown_auth_mode_fails_its_check_and_the_dependent_ones(
    build_world, value
):  # AC-002.7
    world = build_or_fail(
        build_world,
        env={} if value is None else {"CASTLINE_CLAUDE_AUTH": value},
        drop=("CASTLINE_DAILY_BUDGET_USD", *(("CASTLINE_CLAUDE_AUTH",) if value is None else ())),
        runner=PlanDispatcher(),
    )
    report_checks(world)
    doc = check_doc(world)  # control still starts and answers the check
    failing = Strict({c["name"]: c for c in doc["checks"] if c["status"] == "fail"})
    assert doc["passed"] is False
    assert "CASTLINE_CLAUDE_AUTH" in failing["claude auth mode"]["fix"]
    assert "subscription" in failing["claude auth mode"]["fix"]
    assert "api-key" in failing["claude auth mode"]["fix"]
    assert "CASTLINE_CLAUDE_AUTH" in failing["claude credential (control)"]["fix"]
    assert "CASTLINE_CLAUDE_AUTH" in failing["budget policy"]["fix"]
    # one failure never stops the others
    assert "github app key" not in failing
    assert "daily budget setting" not in {c["name"] for c in doc["checks"]}


def test_a_subscription_needs_the_oauth_token_and_names_only_it(build_world):  # AC-002.7
    world = sub_world(
        build_world, env={"ANTHROPIC_API_KEY": "sk-ant-test"}, drop=("CLAUDE_CODE_OAUTH_TOKEN",)
    )
    report_checks(world)
    bad = _failing(world)["claude credential (control)"]
    assert "CLAUDE_CODE_OAUTH_TOKEN" in bad["fix"]
    assert "ANTHROPIC_API_KEY" not in bad["fix"]


def test_an_api_key_install_needs_the_api_key_and_names_only_it(build_world):  # AC-002.7
    world = api_world(
        build_world, env={"CLAUDE_CODE_OAUTH_TOKEN": "claude-token"}, drop=("ANTHROPIC_API_KEY",)
    )
    report_checks(world)
    failing = _failing(world)
    bad = failing["claude credential (control)"]
    assert "ANTHROPIC_API_KEY" in bad["fix"]
    assert "CLAUDE_CODE_OAUTH_TOKEN" not in bad["fix"]
    assert "claude auth mode" not in failing


def test_an_api_key_install_without_a_daily_budget_fails_that_row(build_world):  # AC-002.7
    world = api_world(build_world, drop=("CASTLINE_DAILY_BUDGET_USD",))
    report_checks(world)
    failing = _failing(world)
    assert "CASTLINE_DAILY_BUDGET_USD" in failing["daily budget setting"]["fix"]


@pytest.mark.parametrize("value", ["0", "-5", "abc", "nan"])
def test_a_daily_budget_that_is_not_a_positive_number_fails_that_row(
    build_world, value
):  # AC-002.7
    world = api_world(build_world, env={"CASTLINE_DAILY_BUDGET_USD": value})
    report_checks(world)
    assert "daily budget setting" in _failing(world)


def test_a_subscription_with_a_cost_policy_fails_the_budget_policy_with_the_exact_keys(
    build_world,
):  # AC-002.7
    world = sub_world(build_world, PlanDispatcher.cost_mode(20.0))
    report_checks(world)
    bad = _failing(world)["budget policy"]
    assert bad["fix"] == SUB_FIX
    assert len(bad["fix"]) <= 200


def test_an_api_key_install_with_another_daily_limit_fails_the_budget_policy(
    build_world,
):  # AC-002.7
    world = api_world(build_world, PlanDispatcher.cost_mode(10.0))
    report_checks(world)
    bad = _failing(world)["budget policy"]
    assert bad["fix"] == API_FIX
    assert len(bad["fix"]) <= 200


def test_an_api_key_install_with_a_plan_policy_fails_the_budget_policy(build_world):  # AC-002.7
    world = api_world(build_world, PlanDispatcher(plan=plan_doc(), limit_usd=None))
    report_checks(world)
    assert _failing(world)["budget policy"]["fix"] == API_FIX


def test_an_unreadable_dispatcher_status_fails_the_budget_policy_with_its_error(world):  # AC-002.7
    report_checks(world)
    world.dispatcher.status_fails = True
    failing = _failing(world)
    assert "dispatch state unreadable" in failing["budget policy"]["fix"]
    assert len(failing["budget policy"]["fix"]) <= 200


def test_ctl_check_lists_every_failure_in_one_run_and_exits_1(world, ctl):  # AC-002.7
    world.gh.protected = False
    world.gh.scanning = False
    world.dispatcher.plan = None  # the policy is not mode plan
    report_checks(world)
    code, out = ctl("check")
    assert code == 1
    lines = out.splitlines()
    assert "all checks passed" not in out
    for name in (
        "branch protection on main",
        "secret scanning and push protection",
        "budget policy",
    ):
        assert f"fail  {name}" in lines, out
        i = lines.index(f"fail  {name}")
        assert lines[i + 1].startswith("      fix: ")
        assert len(lines[i + 1].removeprefix("      fix: ")) <= 200
    assert f"      fix: {SUB_FIX}" in lines


def test_ctl_check_on_a_subscription_without_a_budget_prints_all_checks_passed(
    world, ctl
):  # AC-002.7
    report_checks(world)
    code, out = ctl("check")
    assert code == 0
    assert out.splitlines()[-1] == "all checks passed"
    assert any(ln.startswith("ok    claude auth mode") for ln in out.splitlines())
    assert not any("daily budget setting" in ln for ln in out.splitlines())
