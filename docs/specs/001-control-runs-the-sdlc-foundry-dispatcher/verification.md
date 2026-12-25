# Verification — 001 Control runs the sdlc-foundry dispatcher

**Result:** fail
**Commit:** 01294d8 · **Base:** 346977a · **Trace:** 11/11 criteria named by tests · review cycle 4

01294d8 changes only `tests/acceptance/test_owner_calls.py` (adds 119 lines: tests only). No source changed since caf4d17, so the verdicts for AC-001.1 to .7 and .9 to .11 carry over from cycle 3. Cycle 3 checked them against the code at the lines cited.

| Criterion | Verdict | Tests | Implementation | Notes |
|---|---|---|---|---|
| AC-001.1 | met | `tests/acceptance/test_admission.py::test_approved_spec_is_admitted_with_opaque_value`, `::test_unapproved_spec_is_declined`, `::test_label_by_writer_is_admitted_and_frozen`, `::test_label_by_non_writer_is_declined`, `::test_declined_item_gets_no_claim_and_takes_no_slot`, `::test_freeze_comment_roundtrip_and_tamper` | `src/castline_control/admission.py:96`, `:125`, `:209-216` | unchanged |
| AC-001.2 | met | `test_admission.py::test_edited_issue_raises_one_hold_and_keeps_frozen_text`, `::test_missing_freeze_comment_with_label_holds`, `::test_freeze_comment_with_bad_signature_holds`, `::test_freeze_comment_not_by_the_app_is_ignored`, `::test_sweep_holds_edited_frozen_issue_once` | `admission.py:146`, `:165`, `:217-224`, `:238` | unchanged |
| AC-001.3 | met | `tests/acceptance/test_worker_calls.py::test_claim_200_returns_claim_document_unchanged`, `::test_claim_204_carries_dispatcher_reason`, `::test_outcome_runs_report_command_with_outcome_unchanged`, `::test_outcome_refused_is_409_and_books_nothing`, `::test_control_runs_only_dispatcher_verbs_never_a_scheduler` | `src/castline_control/api/worker.py:112-125`, `:128-159`; `cplat.py:159-192` | unchanged |
| AC-001.4 | met | `test_worker_calls.py::test_claim_asks_dispatcher_for_180_minute_lease_and_admission_step`, `::test_expired_lease_is_not_handed_a_token`, `::test_restart_loses_no_started_unit`, `::test_only_control_holds_run_store_credential` | `src/castline_control/cplat.py:163-164` (`--lease 180`), `api/worker.py:177-179`, `ticker.py:62` | unchanged. The 60 s ticker expiry is tested only in unit tests (see Unresolved test-review findings). The journey still has to confirm that the dispatcher rebuilds after a pod reschedule (emptyDir) |
| AC-001.5 | met | `test_worker_calls.py::test_token_201_for_exactly_the_units_repo`, `::test_token_refused_403_changes_nothing`, `::test_token_never_for_run_store_or_system_repo`, `::test_outcome_refused_403_for_claim_not_held_and_changes_nothing`, `::test_outcome_report_command_refusing_the_claim_is_403_claim_not_held`, `::test_claim_not_held_answers_are_identical_so_nothing_is_learned` | `api/worker.py:162-195`, `src/castline_control/github_app.py:19`, `:79-81`, `:178` | unchanged |
| AC-001.6 | met | `tests/acceptance/test_owner_calls.py::test_status_idle_line_shows_two_idle_slots_and_budget`, `::test_status_shows_building_slot_with_worker_label_and_since`, `::test_status_lists_held_stuck_escalated_and_budget_needs_with_reasons`, `::test_status_line_state_paused_and_drained`, `::test_status_credentials_only_within_14_days_or_unknown`, `::test_ctl_status_json_prints_the_document`, `::test_ctl_status_text` | `src/castline_control/status_view.py:36`, `:46`, `:79`, `:101`, `:129`; `ctl.py:46` | unchanged |
| AC-001.7 | met | `test_owner_calls.py::test_pause_passes_drain_to_dispatcher_and_status_shows_state`, `::test_pause_without_running_unit_is_drained_and_resume_runs_again`, `::test_paused_line_hands_out_no_claim_with_dispatchers_reason`, `::test_budget_reached_hands_out_no_claim_and_control_never_stops_units` | `api/owner.py:64-83`, `status_view.py:101` | unchanged |
| AC-001.8 | not met | `test_owner_calls.py::test_control_sends_no_notification_of_its_own` (:250), `::test_edited_issue_hold_is_raised_through_the_dispatcher_only` (:271), `::test_raised_need_is_notified_once_through_the_dispatchers_notify` (:353), `::test_each_item_and_reason_is_notified_once_and_the_budget_once` (:372), `::test_answer_waiting_item_is_notified_before_the_owner_answers` (:388), `::test_pause_start_and_merge_send_no_notification_even_when_the_ticker_runs` (:396); unit: `tests/unit/test_notify_config.py::test_instant_events_per_channel` (:94) | `src/castline_control/notify_config.py:21-32`, `:52-63`; `main.py:84`; `cplat.py:56-59`, `:233-235`; `ticker.py:62`, `:76-77` | Code: looks right. `notify.yaml` turns on escalation, answer, stuck, hold and budget at once on the configured channel. `call_env` passes `XDG_CONFIG_HOME` and the Slack webhook to `cplat`. The ticker runs `dispatch status` (the dispatcher's own pass) and `notify --once`. TEST LOOSER: 01294d8 puts back the cycle-2 tests line for line (same diff as 3e08eb5), not a replacement. Their "once per item and reason", "budget once" and "a repeat sends nothing" all come from the test's own fake `_NotifyingDispatcher` (:300-319). The fake delivers every need in the fake's list on any `notify --once` call and dedups them itself. So the tests show only that control calls `notify --once --repo-dir <system clone>` on each tick. Three gaps: (1) the fake never reads `notify.yaml`, so "through the configured channel" is not asserted. These tests would also pass with budget turned off, which was the real cycle-2 bug. (2) The fake contradicts design.md:56-59: `budget`, `stuck` and `hold` are sent by the dispatcher's own passes (claim, report, status), not by `notify --once`. (3) Dedup is asserted against the fake, not against the dispatcher. The owner's approval covers the test change, but the tests still assert less than the criterion states |
| AC-001.9 | met | `test_owner_calls.py::test_owner_call_without_sign_in_is_401`, `::test_owner_call_without_admin_is_403`, `::test_owner_call_with_token_github_rejects_is_401`, `::test_admin_is_served_by_all_four_calls`, `::test_ctl_without_sign_in_prints_message_and_exits_2`, `::test_ctl_without_admin_exits_2_and_changes_nothing` | `src/castline_control/owner_auth.py:68`, `:95`; `api/check.py:18` | unchanged |
| AC-001.10 | met | `test_owner_calls.py::test_answer_for_waiting_item_goes_to_dispatcher`, `::test_next_claim_after_answer_names_branch_and_commit`, `::test_answer_for_item_not_waiting_is_409_naming_state`, `::test_answer_for_spec_not_waiting_is_409_naming_state`, `::test_answer_for_unknown_item_is_404` | `api/owner.py:85-121`, `items.py` | unchanged |
| AC-001.11 | met | `test_owner_calls.py::test_check_passes_when_everything_is_in_place`, `::test_check_lists_every_failing_piece_in_one_run_with_fixes`, `::test_check_fails_run_store_setting_when_unset`, `::test_check_fails_unreachable_run_store_with_a_fix`, `::test_ctl_check_exit_0_prints_all_checks_passed`, `::test_ctl_check_exit_1_lists_failures_with_fix` | `src/castline_control/install_check.py:49`, `:52`; `ctl.py:80`, `:130` | unchanged. Only the served (first) repo is checked, which is acceptable while M1 serves one repo |

## What would make AC-001.8 met

Replace the fake with a test that cannot pass while a channel is off. Two ways:

- Drive the pinned dispatcher's notify path over the `notify.yaml` that control writes, and assert one delivery per item and reason, one for budget, and none on a repeat.
- Or amend the criterion (`/component:spec --amend 001`) to control's part only: it writes the channel config, passes the env, and runs `dispatch status` and `notify --once` each tick. That part is tested by acceptance tests that assert the written file and the env.

## Non-goals

The spec lists none. Template-owned endpoints are unchanged except `/ready`, as planned. ✔

## Deviations from the plan

- The cycle-3 deviation (frozen test file changed without approval) is resolved: the owner approved the test change and 01294d8 puts the deleted tests back. Acceptable.
- `src/castline_control/notify_config.py` and `tests/unit/test_notify_config.py` are outside every task's `files` (they came in fix rounds). Acceptable.
- The cycle-2 deviations are unchanged and acceptable: env names, no persistent volume, the cycle-1 files, and task g1 in ika100/castline-gitops#11. Every task has `done: true`.

## Contract

No route has changed since cycle 3. Endpoints, codes and bodies match the contract and design.md. ✔

## Unresolved test-review findings

| Test | Criterion | Finding |
|---|---|---|
| `tests/acceptance/test_worker_calls.py` | AC-001.4 | design: the design gives the ticker no constructor, so no acceptance test covers the 60 s lost-lease detection |
| `tests/acceptance/test_owner_calls.py` | AC-001.8 | design: "notified once per item and reason" needs the ticker to run `notify --once`. The restored tests do run it, but the delivery is produced by the test's fake `_NotifyingDispatcher`, which ignores `notify.yaml`. The fake also contradicts the design: budget, stuck and hold are sent by the dispatcher's own passes |

RESULT: fail
