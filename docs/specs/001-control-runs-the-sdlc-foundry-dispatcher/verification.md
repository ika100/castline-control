# Verification — 001 Control runs the sdlc-foundry dispatcher

**Result:** pass
**Commit:** 398be1c · **Base:** 346977a · **Trace:** 11/11 criteria named by tests · review cycle 5

Since cycle 4 (01294d8), the owner amended AC-001.8 to cover only what control writes. The changelog of 2026-12-25 records the amendment, the approval and the re-plan (plan.v1.md kept). The only source change is `src/castline_control/notify_config.py`, which adds `NEVER_ON` and a `RuntimeError` guard in place of the import-time assert (398be1c, bandit B101). `tests/acceptance/test_owner_calls.py` swaps the `_NotifyingDispatcher` tests for tests on the written `notify.yaml`. The user approved that test diff. No other `src/` file changed, so the verdicts for AC-001.1 to .7 and .9 to .11 carry over from cycles 3 and 4. I re-read `api/worker.py:111-195`, `cplat.py:159-235` and `api/owner.py:64-109`, and they still match the lines cited.

| Criterion | Verdict | Tests | Implementation | Notes |
|---|---|---|---|---|
| AC-001.1 | met | `tests/acceptance/test_admission.py::test_approved_spec_is_admitted_with_opaque_value`, `::test_unapproved_spec_is_declined`, `::test_label_by_writer_is_admitted_and_frozen`, `::test_label_by_non_writer_is_declined`, `::test_declined_item_gets_no_claim_and_takes_no_slot`, `::test_freeze_comment_roundtrip_and_tamper` | `src/castline_control/admission.py:96`, `:125`, `:209-216` | unchanged |
| AC-001.2 | met | `test_admission.py::test_edited_issue_raises_one_hold_and_keeps_frozen_text`, `::test_missing_freeze_comment_with_label_holds`, `::test_freeze_comment_with_bad_signature_holds`, `::test_freeze_comment_not_by_the_app_is_ignored`, `::test_sweep_holds_edited_frozen_issue_once` | `admission.py:146`, `:165`, `:217-224`, `:238` | unchanged |
| AC-001.3 | met | `tests/acceptance/test_worker_calls.py::test_claim_200_returns_claim_document_unchanged`, `::test_claim_204_carries_dispatcher_reason`, `::test_outcome_runs_report_command_with_outcome_unchanged`, `::test_outcome_refused_is_409_and_books_nothing`, `::test_control_runs_only_dispatcher_verbs_never_a_scheduler` | `src/castline_control/api/worker.py:111-125`, `:127-159`; `src/castline_control/cplat.py:159-192` | unchanged |
| AC-001.4 | met | `test_worker_calls.py::test_claim_asks_dispatcher_for_180_minute_lease_and_admission_step`, `::test_expired_lease_is_not_handed_a_token`, `::test_restart_loses_no_started_unit`, `::test_only_control_holds_run_store_credential` | `cplat.py:163-164` (`--lease 180`), `api/worker.py:177-179`, `ticker.py:62` | unchanged. Unit tests cover the 60 s ticker expiry; no acceptance test does (see Unresolved test-review findings). The journey still has to confirm that the dispatcher rebuilds after a pod reschedule (emptyDir) |
| AC-001.5 | met | `test_worker_calls.py::test_token_201_for_exactly_the_units_repo`, `::test_token_refused_403_changes_nothing`, `::test_token_never_for_run_store_or_system_repo`, `::test_outcome_refused_403_for_claim_not_held_and_changes_nothing`, `::test_outcome_report_command_refusing_the_claim_is_403_claim_not_held`, `::test_claim_not_held_answers_are_identical_so_nothing_is_learned` | `api/worker.py:161-195`, `src/castline_control/github_app.py:19`, `:79-81`, `:178` | unchanged |
| AC-001.6 | met | `tests/acceptance/test_owner_calls.py::test_status_idle_line_shows_two_idle_slots_and_budget`, `::test_status_shows_building_slot_with_worker_label_and_since`, `::test_status_lists_held_stuck_escalated_and_budget_needs_with_reasons`, `::test_status_line_state_paused_and_drained`, `::test_status_credentials_only_within_14_days_or_unknown`, `::test_ctl_status_json_prints_the_document`, `::test_ctl_status_text` | `src/castline_control/status_view.py:36`, `:46`, `:79`, `:101`, `:129`; `ctl.py:46` | unchanged |
| AC-001.7 | met | `test_owner_calls.py::test_pause_passes_drain_to_dispatcher_and_status_shows_state`, `::test_pause_without_running_unit_is_drained_and_resume_runs_again`, `::test_paused_line_hands_out_no_claim_with_dispatchers_reason`, `::test_budget_reached_hands_out_no_claim_and_control_never_stops_units` | `api/owner.py:64-82`, `cplat.py:205-217`, `status_view.py:101` | unchanged |
| AC-001.8 | met | `test_owner_calls.py::test_notify_yaml_turns_stuck_hold_and_budget_on[github,slack]`, `::test_notify_yaml_enables_nothing_for_pause_start_or_merge[github,slack]`, `::test_notify_yaml_has_desktop_off_everywhere[github,slack]`, `::test_notify_yaml_never_holds_the_slack_webhook`; unit `tests/unit/test_notify_config.py::test_ac_001_8_events_per_mode` | `src/castline_control/notify_config.py:21-35` (`INSTANT_EVENTS` with stuck, hold and budget; `NEVER_ON`), `:54-55` (disjoint guard), `:58-69` (every kind written explicitly, so the preset cannot turn one on), `:72-99`; `src/castline_control/main.py:83-84` (written in `create_app` at startup) | The tests start control through `create_app(..., background=True)` and parse the file it writes. They check that `stuck`, `hold` and `budget` are `instant` on the configured channel for github and slack alike, and that `promote`, `run-done`, `done-on-its-own` and `triage` are `"off"` on every channel. They also check that every event key is one of sdlc-foundry's kinds (`set(events) <= KNOWN_EVENTS`), so control adds no kind of its own. The assertions match the amended criterion. Delivery is out of scope by the criterion's own wording |
| AC-001.9 | met | `test_owner_calls.py::test_owner_call_without_sign_in_is_401`, `::test_owner_call_without_admin_is_403`, `::test_owner_call_with_token_github_rejects_is_401`, `::test_admin_is_served_by_all_four_calls`, `::test_ctl_without_sign_in_prints_message_and_exits_2`, `::test_ctl_without_admin_exits_2_and_changes_nothing` | `src/castline_control/owner_auth.py:68`, `:95`; `api/check.py:18` | unchanged |
| AC-001.10 | met | `test_owner_calls.py::test_answer_for_waiting_item_goes_to_dispatcher`, `::test_next_claim_after_answer_names_branch_and_commit`, `::test_answer_for_item_not_waiting_is_409_naming_state`, `::test_answer_for_spec_not_waiting_is_409_naming_state`, `::test_answer_for_unknown_item_is_404` | `api/owner.py:84-109`, `cplat.py:219-227`, `items.py` | unchanged |
| AC-001.11 | met | `test_owner_calls.py::test_check_passes_when_everything_is_in_place`, `::test_check_lists_every_failing_piece_in_one_run_with_fixes`, `::test_check_fails_run_store_setting_when_unset`, `::test_check_fails_unreachable_run_store_with_a_fix`, `::test_ctl_check_exit_0_prints_all_checks_passed`, `::test_ctl_check_exit_1_lists_failures_with_fix` | `src/castline_control/install_check.py:49`, `:52`; `ctl.py:80`, `:130` | unchanged. Only the served (first) repo is checked, which is acceptable while M1 serves one repo |

## Non-goals

The spec lists none. The template-owned endpoints are unchanged except `/ready`, as planned. No header, footer or navigation exists (API service). ✔

## Deviations from the plan

- `tests/acceptance/test_owner_calls.py` changed outside t13's `files`. Acceptable: plan.md says these are the testers' tests and replace the `_NotifyingDispatcher` / `_ticker` tests, and the user approved the test diff.
- `docs/security/scan-2026-12-25.md` is outside every task's `files`. Acceptable: it is a record of the bandit B101 finding, which 398be1c fixed with the recommended `RuntimeError` guard.
- `notify_config.py` and `tests/unit/test_notify_config.py`, outside every task in cycle 4, now belong to t13. Resolved.
- `done: true` was set by hand on t1 to t12 and g1 during the re-plan. plan.md records this, and those tasks were built in earlier cycles. Acceptable. Every task, t13 included, has `done: true`.
- The earlier deviations are unchanged and acceptable: the env names (`CASTLINE_REPOS`), no persistent volume, and the Dockerfile bundling sdlc-foundry v6.0.0 (recorded in `docs/project-notes.md`).
- `ticker.py` still runs `cplat notify --once` (`cplat.py:233-235`). That matches design.md ("the ticker runs `cplat notify --once` ... for `escalation` and `answer`"); after the amendment no acceptance test covers it.

## Contract

No route has changed since cycle 3. Endpoints, codes and bodies match the contract and design.md. design.md now describes control's notify.yaml write, which matches `notify_config.py` and `main.py:83-84`. ✔

## Unresolved test-review findings

| Test | Criterion | Finding |
|---|---|---|
| `tests/acceptance/test_worker_calls.py` | AC-001.4 | design: the design gives the ticker no constructor, so no acceptance test covers the 60 s lost-lease detection. Not blocking: the criterion leaves lease expiry and re-handout to the dispatcher. Control's part (`--lease 180`, refusing a token after expiry) is asserted, and unit tests cover the ticker |
| `tests/acceptance/test_owner_calls.py` | AC-001.8 | design: "notified once per item and reason" needs the ticker to run `notify --once`. This is out of date: the amended AC-001.8 leaves delivery to sdlc-foundry (spec 264, drills D1 and D5), and the new tests no longer depend on the ticker |

## Mutation check (report only)

18 of 20 mutants of the changed code were caught by the acceptance tests (90 %; spec 152, report only).

Survived (a test that names the criterion would fail if it checked this):
- `src/castline_control/main.py:117 1 → 2`
- `src/castline_control/repo_sync.py:83 True → False`
