# Verification — 002 Usage limit, status and install check follow the Claude auth mode

**Result:** pass
**Commit:** a007d0d · **Base:** a342d95 · **Trace:** 8/8 criteria named by tests (`cplat spec trace`, none missing)

Re-run of the verification of 3740417. Since then only `docs/backlog.md` and `spec.md` changed (a007d0d); no code or test changed. The owner approved the two test changes made after the freeze (C1, C2: commits c039a12 and 3cd32be) on 2027-01-02. This reviewer ran no tests; the verdicts rely on reading the tests and the code.

| Criterion | Verdict | Tests | Implementation | Notes |
|---|---|---|---|---|
| AC-002.1 | met | `tests/acceptance/test_usage_limit_status.py::test_status_api_key_shows_budget_and_no_plan_usage`, `::test_status_subscription_shows_plan_usage_and_no_budget`, `::test_status_without_auth_mode_has_neither_usage_line_and_control_is_not_ready`, `::test_status_line_state_tells_paused_from_paused_and_drained`, `::test_status_lists_a_building_slot_with_its_unit_and_since`, `::test_status_lists_budget_hold_until_midnight_utc`, `::test_status_lists_credentials_expiring_within_14_days_or_unknown`, `::test_ctl_status_*` | `src/castline_control/status_view.py:289-301` (schema 2, `auth_mode`, `budget` api-key only, `plan_usage` subscription only), `status_view.py:214` (`_start_holds`), `src/castline_control/ctl.py:135` (`_usage_lines`), `ctl.py:147` (`render_status`) | exact budget object (20.0 / 3.2 / 00:00 UTC), each usage line null in the other mode, both null without a mode, the three line states, slot `since`, needs with reason, credentials within 14 days or unknown, `--json` equals the API document |
| AC-002.2 | met | `test_usage_limit_status.py::test_plan_usage_maps_the_plan_object_of_the_dispatcher`, `::test_plan_usage_marks_an_estimate`, `::test_plan_usage_maps_the_limit_source_to_usage_limit_message`, `::test_window_stop_hold_names_the_five_hour_reset`, `::test_weekly_stop_hold_names_the_weekly_reset`, `::test_usage_limit_hold_names_its_end_time_before_any_reset`, `::test_ctl_status_prints_the_plan_usage_line_and_the_hold_with_its_end`, `::test_ctl_status_names_the_source_and_prints_no_dollar_figure` | `status_view.py:178` (`_plan_usage`, `limit` → `usage-limit message`, age from `read_at`), `status_view.py:204` (`_plan_hold_until`), `ctl.py:99` (`_plan_usage_line`) | full object equality; the contract's example line asserted verbatim; `"$" not in out` for every source |
| AC-002.3 | met | `tests/acceptance/test_usage_limit_claims.py::test_a_start_hold_answers_204_with_its_reason_and_ends_without_a_restart` (window, weekly, limit), `::test_no_reading_yet_hands_out_exactly_one_of_two_ready_units`; `tests/unit/test_budget_policy.py` | `src/castline_control/api/worker.py:151-157` (policy gate, then the claim passes the dispatcher's reason), `src/castline_control/budget_policy.py:33` (comparison only, no pace, limit or timer state) | 204 header equals the dispatcher's text; one of two handed out; no `budget` need; next claim 200 once the dispatcher's hold ends with nothing changed in control. The "no notification" check (`notify` not among the verbs) cannot fail in a world without the ticker; the check that matters, no need raised, is asserted |
| AC-002.4 | met | `tests/acceptance/test_usage_limit_pinned_cplat.py::test_the_readings_of_an_outcome_reach_the_dispatcher_as_the_newest_reading`, `::test_a_newer_reading_replaces_the_older_one`, `::test_a_usage_limit_outcome_holds_every_hand_off_until_its_reset[3600\|None]`, `::test_the_next_claim_after_the_limit_resumes_the_unit_at_the_reported_head` | `api/worker.py` outcome route (bytes passed to the report command unchanged), `status_view.py:178`, `status_view.py:204`; `scripts/pinned_cplat.py`, `tests/conftest.py` fixture `pinned_cplat` (real v6.3.0 `cplat`, `SubprocessRunner`) | real `cplat`, no fake; readings 37/21 then 52/25 shown; hold `until` within 5 s of `reset_at`, or 60 min when null; resume claim `resume: true`, same branch, `resume_commit` = reported head; two usage limits in a row still hand the unit out with no `stuck` need (the lost-attempt check that tells them apart) |
| AC-002.5 | met | `test_usage_limit_claims.py::test_an_old_reading_without_calibration_opens_one_unit_and_holds_the_other`, `::test_a_running_usage_limit_keeps_both_units_back_on_an_old_reading`, `::test_the_image_pins_the_first_release_with_the_fix_of_issue_1795` | `api/worker.py:148-157` (reason passed through as printed), `status_view.py:238-245` (`held[]` budget details into `start_holds`), `Dockerfile:29` (`SDLC_FOUNDRY_REF=v6.3.0`) | header equals `plan usage unknown (waiting for the new reading)` exactly; status lists that hold; no `budget` need; both held back under a running limit; pin asserted `v6.3.0` |
| AC-002.6 | met | `test_usage_limit_claims.py::test_a_disagreeing_policy_answers_204_and_runs_no_claim_command` (7 mismatch cases), `::test_without_an_auth_mode_nothing_is_handed_out_and_the_reason_is_the_policy_one`, `::test_a_corrected_policy_counts_for_the_claims_after_the_gate_reuse_of_60_seconds`, `::test_the_owners_status_follows_a_corrected_policy_at_once`, `::test_an_agreeing_policy_hands_out_the_claim_unchanged` | `budget_policy.py:33` (`mismatch`), `budget_policy.py:96` (`PolicyGate.check`, 60 s reuse), `api/worker.py:151-157`, `src/castline_control/main.py:149`, `status_view.py:246`; clone refresh each tick, `settings.py:40` (`castline_tick_seconds = 60`), `ticker.py:64` | no `dispatch claim`, running unit untouched, no pause, hold or answer verb, no PUT, PATCH or DELETE to GitHub, status lists the hold. The test covers the 60 s gate reuse; the 60 s clone refresh (spec-001 ticker) is not part of it. The refresh waits 60 s after a whole tick, so the worst case is 120 s plus one tick's duration: a few seconds over the 2 minutes in a slow tick (see Deviations) |
| AC-002.7 | met | `tests/acceptance/test_usage_limit_check.py` (all tests), e.g. `::test_a_missing_or_unknown_auth_mode_fails_its_check_and_the_dependent_ones`, `::test_ctl_check_lists_every_failure_in_one_run_and_exits_1`, `::test_ctl_check_on_a_subscription_without_a_budget_prints_all_checks_passed`; not ready without a mode: `test_usage_limit_status.py::test_status_without_auth_mode_has_neither_usage_line_and_control_is_not_ready` | `src/castline_control/install_check.py:60` (`claude auth mode` first), `install_check.py:157` (daily budget, api-key only), `install_check.py:167-182` (`budget policy` with the exact keys), `install_check.py:184-193` (the mode's credential), `settings.py:58,68,76` | exact fix texts for both modes, at most 200 characters, one line; exit 1, and exit 0 with "all checks passed" on a subscription without a budget |
| AC-002.8 | met | `tests/acceptance/test_usage_limit_guard.py` (9 guard tests), the spec-001 acceptance suite on the default API-key world (`tests/acceptance/conftest.py` `build_world`) | `settings.py:76` (`missing()` by mode), `src/castline_control/cplat.py:55-61` (only the mode's credential), `api/worker.py:151` (the gate lets the claim through when the policy agrees) | claim, outcome, token, budget, pause and resume, answers, sign-in and check all pass with `CASTLINE_CLAUDE_AUTH=api-key` |

## Non-goals

No pace, stop, estimate or limit rule in control. `budget_policy.py` only compares the dispatcher's `plan`, `cost` and `tokens` with the settings. `status_view.py:204` only picks `until` from the dispatcher's fields, as the contract defines. ✔
Control never writes `.platform/dispatch.yml`. It appears in `src/` only in the fix texts (`budget_policy.py:66,71`), and the AC-002.6 test asserts that no writing request goes to GitHub. ✔
No template-owned layout change. ✔

## Deviations from the plan

- AC-002.6, 2-minute bound: the design sets it as 60 s clone refresh plus 60 s gate reuse. The ticker waits its 60 s only after a whole tick (status, freeze sweep, notify), so the bound can run a few seconds over 2 minutes. No test covers the clone part. Acceptable: this is the design's decision, and the gate part is tested. A follow-up could measure the period from the start of a tick, or reuse the gate's status for less than 60 s.
- `.secrets.baseline.json`, `docs/adr/001-*.md`, `docs/adr/002-*.md`, `docs/adr/README.md` and the acceptance test files are in no task's `files`. Acceptable: the ADRs belong to the design, the baseline follows the test key `sk-ant-test`, and the acceptance tests come from the build's test phase.
- Test changes after the freeze, approved by the owner on 2027-01-02 (C1, C2):
  - c039a12: the default acceptance world sets `CASTLINE_CLAUDE_AUTH=api-key`, a daily budget of 20 and `ANTHROPIC_API_KEY`. This is the install AC-002.8 names.
  - 3cd32be, `test_usage_limit_check.py::test_a_missing_app_installation_on_the_line_repo_fails_only_that_row`: it now expects the run store and repo-settings rows to fail as well, because every GitHub row uses the control token of the line repo's installation. The test still asserts the exact failing set, so it is not looser. Left open: the test name still says "only that row", and the run-store fixes ("make … private") do not name the real cause; a follow-up could say "install the App on <line repo> first".
  - 3cd32be, `test_owner_calls.py` (schema 2, `claude auth:` line, check world without the API key) and `test_worker_calls.py` (the spy records only the claim command): these follow the replaced criteria AC-001.6 and AC-001.11 and the gate's status call. Neither is looser.
- 3740417 added a line-level `# pragma: allowlist secret` to `tests/acceptance/conftest.py` (see Suppressions).
- Task `deps` lists `devbox.json` and `devbox.lock`, which did not change. Acceptable: the packages came through `pyproject.toml` and `uv.lock`.
- Every task has `done: true`.

## Contract

Matches `design.md` and the spec's contract: the schema-2 status fields, the order of `start_holds` and its `until` rules, the policy reason `budget policy does not match the install: run castline check`, and the check rows and fix texts. ✔

## Suppressions in acceptance tests

| File | Line | Rule | False positive |
|---|---|---|---|
| `tests/acceptance/conftest.py` | 105 | `pragma: allowlist secret` (detect-secrets) | yes: `sk-ant-test` is a test value, not a key |
| `tests/acceptance/test_usage_limit_*.py`, `usage_support.py`, `real_line_support.py` | 5–11 | `ruff: noqa: E501` (file-wide, line length) | yes: long literal lines (contract example line, fake scripts); this was in the red commit, not added by the build |

## Deferred test approvals

| File | Rule | Reason | Looser |
|---|---|---|---|
| `tests/acceptance/test_worker_calls.py` | assertions kept | spec-001 tests replaced by AC-002.1/AC-002.7 and AC-002.6 (status call before the claim); owner-approved 2027-01-02 | no: the spy keeps only the claim command's result, and the test still asserts exactly one result and that the response bytes equal it |
| `tests/acceptance/test_usage_limit_check.py` | failing set widened | one control token serves every GitHub row; owner-approved 2027-01-02 | no: it still asserts the exact failing set, and that `app installed on <store>` and `github app key` pass |

## Unresolved test-review findings

| Test | Criterion | Finding |
|---|---|---|
| `tests/acceptance/test_usage_limit_pinned_cplat.py::test_a_usage_limit_outcome_holds_every_hand_off_until_its_reset` | AC-002.4 | criterion: its only lost-attempt check is "no stuck need". `::test_the_next_claim_after_the_limit_resumes_the_unit_at_the_reported_head` does tell them apart (two usage limits in a row, still handed out), so the criterion is covered |

## Mutation check (report only)

From the earlier run, unchanged code: 6 of 6 tested mutants of the changed code were caught (6 of 20 tested within the 90 s budget; spec 152, report only).
