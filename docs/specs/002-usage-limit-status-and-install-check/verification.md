# Verification — 002 Usage limit, status and install check follow the Claude auth mode

**Result:** pass
**Commit:** e883bb3 · **Base:** a342d95 · **Trace:** 8/8 criteria named by tests (`cplat spec trace`, none missing)

Re-verification after the owner approved corrections C1 (`tests/acceptance/test_owner_calls.py`, commit 715f20f) and C2 (`tests/acceptance/test_usage_limit_check.py`, commit e883bb3). Since the last verification (bc877d9) only the spec's changelog changed. No code or test file changed after the commits that last touched the two corrected files (566e9a6 and 3cd32be for `test_owner_calls.py`, 3cd32be for `test_usage_limit_check.py`), so the approvals cover the files as they stand at HEAD. The SHA-256 values in the changelog were not recomputed here. Test run given by the caller: `devbox run test-fast` passed, with 3 skips (the smoke tests, which need `SMOKE_BASE_URL`; the `pinned_cplat` fixture fails and never skips). This reviewer ran no tests.

| Criterion | Verdict | Tests | Implementation | Notes |
|---|---|---|---|---|
| AC-002.1 | met | `tests/acceptance/test_usage_limit_status.py::test_status_api_key_shows_budget_and_no_plan_usage`, `::test_status_subscription_shows_plan_usage_and_no_budget`, `::test_status_without_auth_mode_has_neither_usage_line_and_control_is_not_ready`, `::test_status_line_state_tells_paused_from_paused_and_drained`, `::test_status_lists_a_building_slot_with_its_unit_and_since`, `::test_status_lists_budget_hold_until_midnight_utc`, `::test_status_lists_credentials_expiring_within_14_days_or_unknown`, `::test_ctl_status_*` | `src/castline_control/status_view.py:279` (`build`: schema 2, `auth_mode`, `budget` only for api-key, `plan_usage` only for subscription), `status_view.py:214` (`_start_holds`), `src/castline_control/ctl.py:135` (`_usage_lines`), `ctl.py:147` (`render_status`) | checks the exact budget object; each usage line is null in the other mode and both are null without a mode; the three line states; the slot's `since`; needs with their reasons; credentials within 14 days or with unknown expiry; `--json` equals the API document |
| AC-002.2 | met | `test_usage_limit_status.py::test_plan_usage_maps_the_plan_object_of_the_dispatcher`, `::test_plan_usage_marks_an_estimate`, `::test_plan_usage_maps_the_limit_source_to_usage_limit_message`, `::test_window_stop_hold_names_the_five_hour_reset`, `::test_weekly_stop_hold_names_the_weekly_reset`, `::test_usage_limit_hold_names_its_end_time_before_any_reset`, `::test_ctl_status_prints_the_plan_usage_line_and_the_hold_with_its_end`, `::test_ctl_status_names_the_source_and_prints_no_dollar_figure` | `status_view.py:178` (`_plan_usage`: `limit` becomes `usage-limit message`, age counted from `read_at`), `status_view.py:204` (`_plan_hold_until`: `limit_until`, then the 5-hour reset at the stop, else the weekly reset), `ctl.py:99` (`_plan_usage_line`) | compares the whole object; asserts the contract's example line word for word; checks `"$" not in out` for every source |
| AC-002.3 | met | `tests/acceptance/test_usage_limit_claims.py::test_a_start_hold_answers_204_with_its_reason_and_ends_without_a_restart` (window, weekly, limit), `::test_no_reading_yet_hands_out_exactly_one_of_two_ready_units`; `tests/unit/test_budget_policy.py` | `src/castline_control/api/worker.py:151-157` (the policy gate runs first, then the claim passes on the dispatcher's reason), `src/castline_control/budget_policy.py:33` (only compares; keeps no pace, limit or timer state) | the 204 header equals the dispatcher's text; one of two units goes out; no `budget` need; the next claim gets 200 once the dispatcher's hold ends, with nothing changed in control. The "no notification" check (`notify` is not among the verbs called) cannot fail, because the test world has no ticker. The check that matters, that no need is raised, is asserted |
| AC-002.4 | met | `tests/acceptance/test_usage_limit_pinned_cplat.py::test_the_readings_of_an_outcome_reach_the_dispatcher_as_the_newest_reading`, `::test_a_newer_reading_replaces_the_older_one`, `::test_a_usage_limit_outcome_holds_every_hand_off_until_its_reset[3600\|None]`, `::test_the_next_claim_after_the_limit_resumes_the_unit_at_the_reported_head` | the outcome route in `api/worker.py` (passes the bytes to the report command unchanged), `status_view.py:178`, `status_view.py:204`; `scripts/pinned_cplat.py` and the `tests/conftest.py` fixture `pinned_cplat` (the real v6.3.0 `cplat`, run through `SubprocessRunner`) | uses the real `cplat`, no fake; readings 37/21, then 52/25, are shown; the hold's `until` is within 5 s of `reset_at`, or 60 minutes when it is null; the resume claim has `resume: true`, the same branch and `resume_commit` equal to the reported head; after two usage limits in a row the unit is still handed out and there is no `stuck` need |
| AC-002.5 | met | `test_usage_limit_claims.py::test_an_old_reading_without_calibration_opens_one_unit_and_holds_the_other`, `::test_a_running_usage_limit_keeps_both_units_back_on_an_old_reading`, `::test_the_image_pins_the_first_release_with_the_fix_of_issue_1795` | `api/worker.py:151-157` (the reason is passed on as printed), `status_view.py:236-245` (the `detail` of budget `held[]` entries goes into `start_holds`), `Dockerfile:29` (`SDLC_FOUNDRY_REF=v6.3.0`) | the header equals `plan usage unknown (waiting for the new reading)` exactly (`usage_support.py:18`); status lists that hold; no `budget` need; a running limit holds both units back; the pin is asserted as `v6.3.0` |
| AC-002.6 | met | `test_usage_limit_claims.py::test_a_disagreeing_policy_answers_204_and_runs_no_claim_command` (7 mismatch cases), `::test_without_an_auth_mode_nothing_is_handed_out_and_the_reason_is_the_policy_one`, `::test_a_corrected_policy_counts_for_the_claims_after_the_gate_reuse_of_60_seconds`, `::test_the_owners_status_follows_a_corrected_policy_at_once`, `::test_an_agreeing_policy_hands_out_the_claim_unchanged` | `budget_policy.py:33` (`mismatch`), `budget_policy.py:96` (`PolicyGate.check`, reuses a status for 60 s), `api/worker.py:151-157`, `src/castline_control/main.py:149`, `status_view.py:246-247` | no `dispatch claim` runs; the running unit is untouched; no pause, hold or answer verb is called; no PUT, PATCH or DELETE goes to GitHub; status lists the hold. The test covers the 60 s gate reuse but not the spec-001 ticker's clone refresh (see Deviations) |
| AC-002.7 | met | `tests/acceptance/test_usage_limit_check.py` (every test, including C2's `::test_a_missing_app_installation_on_the_line_repo_fails_only_that_row`), `::test_ctl_check_lists_every_failure_in_one_run_and_exits_1`, `::test_ctl_check_on_a_subscription_without_a_budget_prints_all_checks_passed`; not ready without a mode: `test_usage_limit_status.py::test_status_without_auth_mode_has_neither_usage_line_and_control_is_not_ready` | `src/castline_control/install_check.py:60` (`claude auth mode` is the first row), `install_check.py:157` (daily budget, api-key only), `install_check.py:167-182` (`budget policy`, fix text from `budget_policy.py:61`), `install_check.py:184-193` (the mode's own credential), `settings.py:58,68,76` | the fix texts for both modes are exact, at most 200 characters and one line; exits 1 on failure, and exits 0 with "all checks passed" on a subscription without a budget |
| AC-002.8 | met | `tests/acceptance/test_usage_limit_guard.py` (9 guard tests); the spec-001 acceptance suite in the default API-key world (`tests/acceptance/conftest.py` `build_world`, `CASTLINE_CLAUDE_AUTH=api-key`) | `settings.py:76` (`missing()` follows the mode), `src/castline_control/cplat.py:55-61` (passes only the mode's credential), `api/worker.py:151` (the gate lets the claim through when the policy agrees) | claim, outcome, token, budget, pause and resume, answers, sign-in and check all pass with `CASTLINE_CLAUDE_AUTH` set |

## Corrections C1 and C2 against the spec and the code

- **C1, `tests/acceptance/test_owner_calls.py`:**
  - The test now asserts status `schema == 2`, a `claude auth:` line as the second line of the text output, and a check world without `ANTHROPIC_API_KEY` and `CASTLINE_DAILY_BUDGET_USD`. These follow the replaced AC-001.6 and AC-001.11 and the contract. The code matches: `status_view.py:290` and `ctl.py:150`.
  - The "no budget field in settings" assertion now allows exactly `castline_daily_budget_usd`. That agrees with the spec's notes and `docs/project-notes.md`: the value is read only for the comparison (`settings.py:37`). The check that no budget state is kept in the state dir is unchanged.
  - Not looser against any active criterion.
- **C2, `tests/acceptance/test_usage_limit_check.py::test_a_missing_app_installation_on_the_line_repo_fails_only_that_row`:**
  - The test now expects the run-store and repo-settings rows to fail as well. This matches the code: every GitHub row uses the control token of the line repo's installation.
  - It still asserts the exact failing set, that `app installed on <store>` and `github app key` pass, and that the fix is one short line, so it is not looser.
  - Left open (cosmetic): the test name still says "only that row".

## Non-goals

- Control has no pace, stop, estimate or limit rule of its own. `budget_policy.py` only compares the dispatcher's `plan`, `cost` and `tokens` with the settings, and `status_view.py:204` only picks `until` from the dispatcher's fields, as the contract defines. ✔
- Control never writes `.platform/dispatch.yml`. The file name appears in `src/` only in the fix texts (`budget_policy.py:66,71`), and the AC-002.6 test asserts that no write request goes to GitHub. ✔
- No template-owned layout changed. ✔

## Deviations from the plan

- **AC-002.6, the 2-minute bound:** the design builds it from a 60 s clone refresh plus the 60 s gate reuse. The ticker waits its 60 s only after a whole tick, so the bound can run a few seconds over 2 minutes, and no test covers the clone part. Acceptable: this is the design's decision and the gate part is tested. Possible follow-up: time the period from the start of a tick.
- **Files in no task's `files`:** `.secrets.baseline.json`, `docs/adr/001-*.md`, `docs/adr/002-*.md`, `docs/adr/README.md` and the acceptance test files. Acceptable: the ADRs come from the design, the baseline follows the test key `sk-ant-test`, and the acceptance tests come from the build's test phase.
- **Test changes after the freeze:**
  - `tests/acceptance/conftest.py` (c039a12, 3740417): the default world is an API-key install with a budget of 20, which is the install AC-002.8 names.
  - `tests/acceptance/test_worker_calls.py` (3cd32be): the spy now records only the claim command. This file is outside C1 and C2 and is listed under Deferred test approvals as not looser.
  - `test_owner_calls.py` and `test_usage_limit_check.py` are now covered by C1 and C2.
- **Deps task:** it lists `devbox.json` and `devbox.lock`, which did not change. Acceptable: the packages came through `pyproject.toml` and `uv.lock`.
- Every task has `done: true`.

## Contract

Matches `design.md` and the spec's contract:
- the schema-2 status fields
- the order of `start_holds` and its `until` rules
- the policy reason `budget policy does not match the install: run castline check`
- the check rows and their fix texts ✔

## Suppressions in acceptance tests

| File | Line | Rule | False positive |
|---|---|---|---|
| `tests/acceptance/conftest.py` | 105 | `pragma: allowlist secret` (detect-secrets) | yes: `sk-ant-test` is a test value, not a key |
| `tests/acceptance/test_usage_limit_*.py`, `usage_support.py`, `real_line_support.py` | 3–9 | `ruff: noqa: E501` (file-wide, line length) | yes: long literal lines (the contract's example line, fake scripts); it was already in the red commit |

## Deferred test approvals

| File | Rule | Reason | Looser |
|---|---|---|---|
| `tests/acceptance/test_worker_calls.py` | assertions kept | the gate's status call runs before the claim (AC-002.6) | no: the spy keeps only the claim command's result, and the test still asserts exactly one result and that the response bytes equal it |
| `tests/acceptance/test_usage_limit_check.py` | failing set widened | one control token serves every GitHub row; approved by the owner as C2 | no: it still asserts the exact failing set, and that `app installed on <store>` and `github app key` pass |
| `tests/acceptance/test_owner_calls.py` | schema 2, auth line, budget field allowed | follows the replaced AC-001.6 and AC-001.11 and the read-only daily budget; approved by the owner as C1 | no: the state dir still holds no budget file and the view still follows the dispatcher at once |

## Unresolved test-review findings

| Test | Criterion | Finding |
|---|---|---|
| `tests/acceptance/test_usage_limit_pinned_cplat.py::test_a_usage_limit_outcome_holds_every_hand_off_until_its_reset` | AC-002.4 | criterion: its only lost-attempt check is "no stuck need". `::test_the_next_claim_after_the_limit_resumes_the_unit_at_the_reported_head` does tell the cases apart (two usage limits in a row, and the unit is still handed out), so the criterion is covered |

## Mutation check (report only)

From the earlier run, on code that has not changed since: all 6 tested mutants of the changed code were caught (the 90 s budget allowed 6 of 20; spec 152, report only).
