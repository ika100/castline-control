# Verification — 002 Usage limit, status and install check follow the Claude auth mode

**Result:** pass
**Commit:** 3740417 · **Base:** a342d95 · **Trace:** 8/8 criteria named by tests

| Criterion | Verdict | Tests | Implementation | Notes |
|---|---|---|---|---|
| AC-002.1 | met | `tests/acceptance/test_usage_limit_status.py::test_status_api_key_shows_budget_and_no_plan_usage`, `::test_status_subscription_shows_plan_usage_and_no_budget`, `::test_status_without_auth_mode_has_neither_usage_line_and_control_is_not_ready`, `::test_status_line_state_tells_paused_from_paused_and_drained`, `::test_status_lists_a_building_slot_with_its_unit_and_since`, `::test_status_lists_budget_hold_until_midnight_utc`, `::test_status_lists_credentials_expiring_within_14_days_or_unknown`, `::test_ctl_status_*` | `src/castline_control/status_view.py:290` (schema 2, auth_mode, budget api-key only, plan_usage subscription only, start_holds), `status_view.py:214` (`_start_holds`), `src/castline_control/ctl.py:147` (`render_status`), `ctl.py:135` (`_usage_lines`) | exact budget object (20.0 / 3.2 / reset 00:00 UTC), `plan_usage` null with api-key and vice versa, both null without a mode, line states, slot `since`, needs with reason, credentials in 14 days or unknown, text and `--json` equal to the API document |
| AC-002.2 | met | `test_usage_limit_status.py::test_plan_usage_maps_the_plan_object_of_the_dispatcher`, `::test_plan_usage_marks_an_estimate`, `::test_plan_usage_maps_the_limit_source_to_usage_limit_message`, `::test_window_stop_hold_names_the_five_hour_reset`, `::test_weekly_stop_hold_names_the_weekly_reset`, `::test_usage_limit_hold_names_its_end_time_before_any_reset`, `::test_ctl_status_prints_the_plan_usage_line_and_the_hold_with_its_end`, `::test_ctl_status_names_the_source_and_prints_no_dollar_figure` | `status_view.py:178` (`_plan_usage`, `limit` → `usage-limit message`, age from `read_at`), `status_view.py:204` (`_plan_hold_until`), `ctl.py:99` (`_plan_usage_line`), `ctl.py:135` (no `$` outside api-key) | full object equality; contract example line asserted verbatim; `"$" not in out` for every source |
| AC-002.3 | met | `tests/acceptance/test_usage_limit_claims.py::test_a_start_hold_answers_204_with_its_reason_and_ends_without_a_restart` (window, weekly, limit), `::test_no_reading_yet_hands_out_exactly_one_of_two_ready_units`; `tests/unit/test_budget_policy.py` | `src/castline_control/api/worker.py:148-157` (gate, then claim desk passes the dispatcher's reason), `budget_policy.py:33` (comparison only, no timer state) | 204 reason equals the dispatcher's text, one of two handed out, no budget need, no `notify` verb, next claim 200 after the hold ends with nothing changed in control. Claim transport is tested with the status-shaped fake; the real-`cplat` usage-limit hold is covered under AC-002.4 |
| AC-002.4 | met | `tests/acceptance/test_usage_limit_pinned_cplat.py::test_the_readings_of_an_outcome_reach_the_dispatcher_as_the_newest_reading`, `::test_a_newer_reading_replaces_the_older_one`, `::test_a_usage_limit_outcome_holds_every_hand_off_until_its_reset[3600\|None]`, `::test_the_next_claim_after_the_limit_resumes_the_unit_at_the_reported_head` | `api/worker.py:174` (outcome bytes passed to `report-claim` unchanged), `status_view.py:178`, `status_view.py:204`; `scripts/pinned_cplat.py:67` and `tests/conftest.py` `pinned_cplat` fixture (real v6.3.0 `cplat`, `SubprocessRunner`) | readings 37/21 then 52/25 shown; hold `until` within 5 s of `reset_at` or 60 min when null; resume claim has `resume: true`, same branch, `resume_commit == head`; two usage limits in a row still hand the unit out with no `stuck` need (the discriminating lost-attempt check) |
| AC-002.5 | met | `test_usage_limit_claims.py::test_an_old_reading_without_calibration_opens_one_unit_and_holds_the_other`, `::test_a_running_usage_limit_keeps_both_units_back_on_an_old_reading`, `::test_the_image_pins_the_first_release_with_the_fix_of_issue_1795` | `api/worker.py:148` (reason passed through as printed), `status_view.py:238-245` (`held[]` budget details into `start_holds`), `Dockerfile:29` (`SDLC_FOUNDRY_REF=v6.3.0`) | header equals `plan usage unknown (waiting for the new reading)` exactly; status lists that hold; both held back under a running limit; pin asserted `v6.3.0` |
| AC-002.6 | met | `test_usage_limit_claims.py::test_a_disagreeing_policy_answers_204_and_runs_no_claim_command` (7 mismatch cases), `::test_without_an_auth_mode_nothing_is_handed_out_and_the_reason_is_the_policy_one`, `::test_a_corrected_policy_counts_for_the_claims_after_the_gate_reuse_of_60_seconds`, `::test_the_owners_status_follows_a_corrected_policy_at_once`, `::test_an_agreeing_policy_hands_out_the_claim_unchanged` | `budget_policy.py:33` (`mismatch` table), `budget_policy.py:96` (`PolicyGate.check`, 60 s reuse), `api/worker.py:151-157`, `main.py:149`, `status_view.py:246` | no `dispatch claim` call, running unit untouched, no pause/hold/answer verb, no PUT/PATCH/DELETE to GitHub, status lists the hold; 60 s reuse + 60 s clone refresh keeps the 2-minute bound |
| AC-002.7 | met | `tests/acceptance/test_usage_limit_check.py` (all 20 tests), e.g. `::test_a_missing_or_unknown_auth_mode_fails_its_check_and_the_dependent_ones`, `::test_ctl_check_lists_every_failure_in_one_run_and_exits_1`, `::test_ctl_check_on_a_subscription_without_a_budget_prints_all_checks_passed`; not ready without a mode: `test_usage_limit_status.py::test_status_without_auth_mode_has_neither_usage_line_and_control_is_not_ready` | `src/castline_control/install_check.py:60` (`claude auth mode` first), `install_check.py:157` (daily budget api-key only), `install_check.py:167-182` (`budget policy` with exact keys), `install_check.py:184-193` (mode's credential), `settings.py:58,68,76` | exact fix texts for both modes, ≤200 chars, one line, exit 1 / exit 0 with "all checks passed" on a subscription without a budget |
| AC-002.8 | met | `tests/acceptance/test_usage_limit_guard.py` (9 guard tests), spec-001 acceptance suite on the default API-key world (`tests/acceptance/conftest.py` `build_world`) | `settings.py:76` (`missing()` by mode), `cplat.py:55-61` (only the mode's credential), `api/worker.py:151` (gate is a no-op when the policy agrees) | claim, outcome, token, budget, pause/resume, answers, sign-in and check all pass with `CASTLINE_CLAUDE_AUTH=api-key` |

## Non-goals

No pace, stop, estimate or limit rule in control: `budget_policy.py` only compares the dispatcher's `plan`/`cost`/`tokens` with the settings, `status_view.py:204` only picks `until` from dispatcher fields as the contract defines. ✔
Control never writes `.platform/dispatch.yml`: the only mentions in `src/` are the fix texts (`budget_policy.py:66,71`), and the AC-002.6 test asserts no writing GitHub request. ✔
No template-owned layout change. ✔

## Deviations from the plan

- `.secrets.baseline.json`, `docs/adr/001-*.md`, `docs/adr/002-*.md`, `docs/adr/README.md` and the acceptance test files are in no task's `files`; acceptable: ADRs are the design's, the baseline follows the new test key `sk-ant-test`, acceptance tests come from the build's test phase.
- `tests/acceptance/test_usage_limit_check.py::test_a_missing_app_installation_on_the_line_repo_fails_only_that_row` was changed after the freeze (commit 3cd32be): it now expects the run store and repo-settings rows to fail too, because every GitHub row uses the control token of the line repo's installation (spec-001 behaviour, unchanged here). Acceptable: AC-002.7 asks for every failing check in one run and the test still asserts the exact failing set; but the test name says "only that row" and the design does not yet record the dependency (pending design correction). The run store rows then carry fixes ("make … private") that do not name the real cause; a follow-up could make them say "install the App on <line repo> first".
- Spec-001 tests in `tests/acceptance/test_owner_calls.py` changed for replaced criteria AC-001.6/AC-001.11 (schema 2, `claude auth:` line, settings may hold `castline_daily_budget_usd`, check world drops the API key); acceptable, these follow AC-002.1/AC-002.7 and the spec's note that the daily budget is now read.
- Task `deps` lists `devbox.json`, `devbox.lock`, which did not change; acceptable (the packages came through `pyproject.toml`/`uv.lock`).
- Every task has `done: true`.

## Contract

Matches `design.md` and the spec contract: schema-2 status fields, `start_holds` order and `until` rules, the policy reason `budget policy does not match the install: run castline check`, the check rows and fix texts. ✔

## Deferred test approvals

| File | Rule | Reason | Looser |
|---|---|---|---|
| `tests/acceptance/test_worker_calls.py` | assertions kept | spec-001 tests replaced by AC-002.1/AC-002.7 and AC-002.6 (status call before the claim) | no: the spy now keeps only the claim command's result, and the test still asserts that exactly one result exists and that the response bytes equal it |

## Unresolved test-review findings

| Test | Criterion | Finding |
|---|---|---|
| `tests/acceptance/test_usage_limit_pinned_cplat.py::test_a_usage_limit_outcome_holds_every_hand_off_until_its_reset` | AC-002.4 | criterion: its lost-attempt check is only "no stuck need"; the check that tells them apart is in `::test_the_next_claim_after_the_limit_resumes_the_unit_at_the_reported_head` (two usage limits in a row, still handed out), so the criterion is covered |

## Mutation check (report only)

6 of 20 mutants tested in 90 s (time budget of 90 s, `--budget`); the score covers the tested ones.

6 of 6 mutants of the changed code were caught by the acceptance tests (100 %; spec 152, report only).
