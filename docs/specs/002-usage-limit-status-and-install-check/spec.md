---
spec_id: 002-usage-limit-status-and-install-check
title: Usage limit, status and install check follow the Claude auth mode
status: done
priority: P1
shape: service-python
parent: ika100/castline-gitops:001-m1-one-owner-s-server
---

# 002 — Usage limit, status and install check follow the Claude auth mode

## Problem

sdlc-foundry already turns an approved spec into shipped software, but only while a developer's laptop runs its dispatcher: nights and weekends pass unused, and work stops when the laptop closes. An owner who wants the backlog worked through around the clock has no safe way to do it today: no install, no isolation for workers that read text written by strangers, no stated list of what leaves the server, and no view of the server's own health. M1 is the thinnest line that changes this: one owner's server, a control service running the dispatcher, two worker slots, installed with one command, with the threat model written and tested, ending with a measured journey. It builds on sdlc-foundry specs 262 (unattended dispatcher), 263 (versioned public `cplat` JSON outputs), 264 (caller-raised holds) and 265 (remote slots), and talks to sdlc-foundry only through `cplat … --json` outputs and the plugins.

## System context

Slice of the system plan `001-m1-one-owner-s-server` in `ika100/castline-gitops` for `castline-control` (service-python). The system criteria and the contract below are binding: every criterion of this spec implements one of them and names it: `(system AC-<NNN>.<n>)`.

### System criteria

- **AC-001.3** Given an issue or spec in a repo on the line, when control decides whether to create a unit, then a unit is created only from an owner action that control verifies in GitHub (a spec approved on main, or a triage label applied by someone with write access), a label applied by someone without write access creates no unit, the unit's claim carries the issue text frozen at triage with its SHA-256, an edit of the issue after triage holds the unit and asks the owner (AC-001.12), and no worker ever reads the live issue.
- **AC-001.4** Given two units ready for the line, when the server runs unattended, then the sdlc-foundry dispatcher in control hands one unit to each of the 2 worker slots as its remote slots, each slot builds it with its pinned sdlc-foundry release in a fresh container used for that one unit only, and each unit ends as a pull request merged on green CI, escalated or held; a slot never holds two units at once, and no scheduler other than the dispatcher decides which unit runs on which slot.
- **AC-001.5** Given a slot building a unit, when its worker is killed or stops working, then the dispatcher notices the loss when the unit's lease runs out, 180 minutes after the hand-off with no renewal, so the loss is noticed at most 180 minutes late, and the unit is handed out once more; a slot whose unit is still building 5 minutes before its lease runs out ends that build itself and exits, so no unit is ever built by two slots at once, and the next slot resumes from the last checkpoint pushed to the unit's branch, losing at most the work since that checkpoint; reaching the lease limit counts as a loss; when that second attempt is also lost, the unit becomes the dispatcher's need of kind `stuck` with the reason "slot lost twice" and is not handed out again; an item that control's admission step declines before a hand-off does not count as an attempt; and when control itself is killed and restarts, the dispatcher rebuilds its state from GitHub and the run store, so that no started unit is lost or built twice.
- **AC-001.7** Given the threat model in the system repo, when the threat-model tests run in CI, then the model names what a hostile issue text and a stolen worker token could do, and tests show that a unit's token is refused for any repo outside that unit, for workflow file changes and for a push to main; that a slot's request to act on, or get a token for, an item it was not given (presenting another item's opaque admission value, or none) is refused by control; that a slot building a unit gets a fresh token from control before its current one expires; and that a change to a CI file cannot merge without the owner's CODEOWNERS review.
- **AC-001.9** Given slots building units, when the owner pauses the line, then the dispatcher hands out no new unit, the running units run to their end, and no notification is sent (AC-001.12); status shows the line state at every moment: "running", "paused" while units still run, and "paused, drained" once nothing runs; when the owner resumes, ready units are handed out again and status shows "running".
- **AC-001.12** Given a unit that sdlc-foundry holds, escalates or marks `stuck` (such as "slot lost twice"), a reached daily budget on an API-key install (the dispatcher's `budget` need, AC-001.17), or a unit that Castline itself holds without the owner causing it (an issue edited after triage, raised as spec 264's need of kind `hold`), when the need is raised, then the owner receives one sdlc-foundry notification per item and reason through the configured channels, delivered from the server and naming the item and the reason, and a reached budget is notified once; a repeat of the same need for the same item and reason sends nothing more; the owner's pause of the line, a unit that starts and a unit that merges send no notification; and Castline sends no notification kind of its own.
- **AC-001.14** Given control's API for status, pause, resume and answer, when a caller tries to reach it from outside the cluster, then no connection is possible; when a caller inside the cluster calls any of the four without a GitHub sign-in, then it is refused with 401, and with a sign-in but without admin rights on the system repo it is refused with 403, in both cases with a message naming the missing sign-in or right and with the line state and every unit unchanged; a signed-in admin of the system repo gets the status view, changes the line state or answers a unit.
- **AC-001.16** Given a unit that was escalated or held waiting for the owner's answer, or a unit waiting for a hand-off while the line is paused or the `budget` need is raised (no unit is ever stopped mid-build by a pause or the budget), when its wait ends (the owner runs `castline answer <item> <text>` on the host, which passes the answer to the dispatcher in control, the line resumes, or the budget resets or is raised), then the unit continues on a new container from its branch on GitHub at the exact commit that the hand-off to the slot names, the slot gets everything it needs from the hand-off and reads nothing from the run store, the answer reaches the unit, and no step it had finished runs again; an answer for an item that waits for no answer is refused with a message naming the item's state, and nothing changes.
- **AC-001.17** Given an install whose Claude auth mode is API key, with a daily budget in USD, when the cost of today's units, each reported back by its slot into the dispatcher's ledger, reaches it, then the dispatcher raises its need of kind `budget`, hands out no new unit, the running units run to their end, so the day's cost exceeds the budget by at most the cost of the units already running on the 2 slots, status shows the budget need (AC-001.21), the owner is notified of it once (AC-001.12), and the line resumes by itself at 00:00 UTC or when the owner raises the budget.
- **AC-001.18** Given an install whose Claude auth mode is subscription, when the plan's 5-hour window reaches 80 % or the weekly usage is at or ahead of the pace (92 % of the weekly limit by the weekly reset, times the share of the week that has passed), then the dispatcher hands out no new unit, the running units run to their end, status shows the hold with its reason (window stop or weekly pace) and the reset time, no notification is sent, and hand-offs continue by themselves once the window has reset or the weekly usage is behind the pace; below the window stop and behind the pace units go out to both slots, and no dollar figure ever holds a start on such an install.
- **AC-001.19** Given an install whose Claude auth mode is subscription, when a unit ends with Claude's usage-limit message, then no unit is handed out until the reset that message names, or for 60 minutes when it names none, status shows this hold with its end time, no unit spends usage credits (paid usage beyond the plan), the interrupted unit does not count as a lost attempt (AC-001.5), and after the hold it continues on a new container from its branch at the commit the hand-off names, without repeating finished steps (as AC-001.16).
- **AC-001.20** Given an install whose Claude auth mode is subscription, when a slot reports a unit's outcome, then the outcome carries the plan readings of that run back into the dispatcher in control and the stops of AC-001.18 use the newest reading; with no reading yet exactly one unit is handed out to produce the first one while every other ready unit shows "held: plan usage unknown (waiting for the first reading)", with no `budget` need and no notification; a reading older than 30 minutes is replaced by an estimate from the tokens booked since then and status marks it as an estimate; and when a reading is older than 30 minutes and no estimate can be made, exactly one unit is handed out to produce a new one, as with no reading yet, unless a usage-limit hold still runs (AC-001.19), so the line never stays held for want of a reading and needs no interactive session on the server.
- **AC-001.21** Given a running server, when the owner asks control for status, then one view shows the Claude auth mode, each slot (idle, or the unit it builds and since when), every held, stuck or escalated unit with its reason, every hold on new hand-offs with its reason, the `budget` need while it is raised, the usage line of the auth mode (API key: the cost today from the dispatcher's ledger, including the cost each slot reported back, against the daily budget; subscription: the 5-hour window and the weekly usage in percent with the window stop, the weekly pace and target, both reset times, and the age and source of the reading: reading, estimate or usage-limit message), and every credential that expires within 14 days with its expiry date (or "expiry unknown" when it cannot be read), both as readable text and as JSON.
- **AC-001.22** Given an install where one or more required pieces are missing or wrong (the Claude auth mode setting, which must be `subscription` or `api-key`, the Claude credential, GitHub App key or its installation on a repo, branch protection on main, secret scanning and push protection, the daily budget setting on an API-key install, the private sdlc-foundry run store setting or access to that store, outbound access to an allowlisted host), when the owner runs the install check, then it lists every missing piece in one run, each with a one-line fix, and exits non-zero; with every piece present it reports all checks passed and exits zero; a subscription install without a daily budget passes that check.

### Contract

Base URL inside the namespace: `http://castline-control` (Service port 80). JSON bodies in UTF-8; times in RFC 3339 UTC. `item_id` is the dispatcher's item id as `cplat needs --json` shows it, percent-encoded in paths. The claim and outcome documents are spec 265's (`"schema": 1`). Castline passes them unchanged and does not restate their fields.

**Worker authentication:**
- Every worker call carries `Authorization: Bearer <CASTLINE_WORKER_AUTH>`. A missing or wrong value gets 401 with code `worker_auth`.
- Claim calls (token, outcome) also carry `X-Castline-Admission-Value: <value>`, the claim's `admission_value`. A missing or wrong value, a claim the caller was not handed, or a claim no longer open gets 403 with code `claim_not_held`. The value is checked first, so a caller without it learns nothing about the claim.
- `worker_id` (the pod's `HOSTNAME`) is a display label for status, not an identity.

**Owner authentication:** owner calls carry `Authorization: Bearer <GitHub token>`.
- No token: 401, code `github_signin_missing`.
- A token whose user lacks admin on the system repo: 403, code `admin_required`.
- Both leave the line state and every unit unchanged.

### Worker calls (provider castline-control, consumer castline-worker)

`POST /v1/slots/claim`
- Request: `{worker_id: str}`.
- `200`: the claim document as the claim command printed it, with `lease_expires_at` 180 minutes after the hand-off.
- `204`: no claim, with header `X-Castline-Reason` set to the dispatcher's `reason` (none ready, slots full, paused, budget, declined by admission, a plan stop, a usage limit, waiting for the first reading). Control adds one reason of its own, `budget policy does not match the install: run castline check`; the claim command is then not run.

`POST /v1/claims/{claim_id}/outcome`
- Request: the outcome document as the build command wrote it, byte for byte, including `readings` (object or null) and, for `usage-limit`, `reset_at` (string or null).
- `200` `{result: "reported"|"already reported"|"stale"}`, mapping the report command's exit 0, its `already reported` line, and exit 3.
- `409` code `outcome_refused`, with the report command's one-line problem; nothing is booked.
- `403` code `claim_not_held`.

`POST /v1/claims/{claim_id}/token`
- Request: `{worker_id: str}`.
- `201` `{token: str, expires_at: str, repos: [str], permissions: {contents: "write", pull_requests: "write", actions: "write", checks: "read", statuses: "read", metadata: "read"}}`. Valid at most 1 hour. `actions: write` lets `cplat pr wait` rerun stuck or flaky CI runs. Never `workflows` or `administration`, and never the run store or the system repo.
- `403` code `claim_not_held`.

`POST /v1/workers/{worker_id}/checks`
- Request: `{sdlc_foundry_version: str, checks: [{name: str, status: "ok"|"fail", fix: str|null}], claude_credential_expires_at: str|null}`.
- `204`: recorded.
- Check names: `claude_auth_mode`, `claude_credential`, `proxy_anthropic`, `proxy_github`. With a failing `claude_auth_mode` the worker sends no claim call.

### Owner calls (provider castline-control; caller `castline-ctl` in the control pod, reached through the `castline` host command of castline-gitops)

`GET /v1/status`
- `200` `{schema: 2, auth_mode: "subscription"|"api-key"|null, line_state: "running"|"paused"|"paused, drained", slots: [{worker_id: str|null, state: "idle"|"building", claim_id: str|null, item_id: str|null, since: str|null, lease_expires_at: str|null}], needs: [{item_id: str|null, kind: "hold"|"escalation"|"stuck"|"answer"|"budget", reason: str, since: str, waits_for_answer: bool}], start_holds: [{reason: str, until: str|null}], budget: {daily_usd: number, used_usd: number, usage_unknown: bool, resets_at: str, reached: bool}|null, plan_usage: {source: "reading"|"estimate"|"usage-limit message"|"unknown", read_at: str|null, age_minutes: int|null, five_hour: {used_percent: number|null, stop_percent: number, resets_at: str|null}, week: {used_percent: number|null, pace_percent: number|null, target_percent: number, resets_at: str|null}}|null, credentials: [{name: str, expires_at: str|null, expiry_unknown: bool}]}`.
- `auth_mode` is null when the setting is missing or unknown; `budget` and `plan_usage` are then both null.
- `budget` is null on a subscription and `plan_usage` is null with an API key. `plan_usage` is also null on a subscription whose line repo is not in mode `plan`; the policy hold then says why.
- `plan_usage.source` maps the dispatcher's `limit` to `usage-limit message`; the other values pass unchanged. `age_minutes` counts from `read_at`.
- `start_holds` lists every reason why no new unit, or only one, is handed out: `paused`, `budget` (`until` = 00:00 UTC), the dispatcher's `plan.hold` text, `plan usage unknown (waiting for the first reading)` while `plan.first_reading` is true, any other text the dispatcher gives its `held[]` entries with reason `budget` (such as `usage unknown: <unit>`), and the policy reason above. An empty list means nothing holds hand-offs.
- `until` of a plan hold: `plan.limit_until` when set; else the 5-hour reset when that window is at its stop; else the weekly reset. A weekly pace hold can end earlier, once the usage is behind the pace. It is null for `paused`, the first reading and the policy reason.
- `credentials` lists only those expiring within 14 days or with unknown expiry.
- `castline-ctl status` prints the same as text, with the usage line of the mode, for example `plan usage: 5h 83 % (stop 80 %, resets 15:45 UTC), week 41 % (pace 46 %, target 92 %, resets Mon 00:00 UTC), reading 4 min old`; `--json` prints this document.

`POST /v1/line/pause`, `POST /v1/line/resume`
- No body. `200` `{line_state: str}`.

`POST /v1/items/{item_id}/answer`
- Request: `{text: str}`.
- `200` `{item_id: str, state: "answered"}`.
- `409` code `not_waiting`, whose message names the item's current state (for example "item owner/repo#12 is building, it waits for no answer"). Nothing changes.
- `404` code `unknown_item`.

`GET /v1/check`
- `200` `{passed: bool, checks: [{name: str, status: "ok"|"fail", fix: str|null}]}`.
- `castline-ctl check` exits 0 when `passed`, else 1. It is guarded like the other owner calls.
- New or changed rows: `claude auth mode`; `claude credential (control)`, for the mode's own credential; `daily budget setting`, present only with `api-key`; `budget policy`, with one of these fixes:
  - subscription: `set budget to {mode: plan} without usd_per_day, usd_per_month and tokens_per_day in .platform/dispatch.yml of <line repo>`
  - api-key: `set budget to {mode: cost, usd_per_day: <installed budget>} in .platform/dispatch.yml of <line repo>, or re-run the install with its value`

Reasons Castline relies on, in sdlc-foundry's wording (A25): `slot lost twice` (`stuck` need), the `budget` need, and `issue edited after triage` (spec 264 `hold`, raised by control). Other reasons pass through unchanged. No plan stop, usage-limit hold or wait for a first reading is a need, and none sends a notification.

### Rules

```yaml
rules:
  - id: claim-worker-id-required
    endpoint: POST /v1/slots/claim
    field: worker_id
    kind: required
    value: true
    code: missing
    provider: castline-control
    consumers: [castline-worker]
  - id: claim-worker-id-max
    endpoint: POST /v1/slots/claim
    field: worker_id
    kind: max_length
    value: 253
    code: string_too_long
    provider: castline-control
    consumers: [castline-worker]
  - id: outcome-schema
    endpoint: POST /v1/claims/{claim_id}/outcome
    field: schema
    kind: allowed
    value: [1]
    code: literal_error
    provider: castline-control
    consumers: [castline-worker]
  - id: outcome-values
    endpoint: POST /v1/claims/{claim_id}/outcome
    field: outcome
    kind: allowed
    value: [ready-to-land, done, escalated, unfinished, usage-limit]
    code: literal_error
    provider: castline-control
    consumers: [castline-worker]
  - id: outcome-admission-value-max
    endpoint: POST /v1/claims/{claim_id}/outcome
    field: admission_value
    kind: max_length
    value: 4096
    code: string_too_long
    provider: castline-control
    consumers: [castline-worker]
  - id: checks-version-required
    endpoint: POST /v1/workers/{worker_id}/checks
    field: sdlc_foundry_version
    kind: required
    value: true
    code: missing
    provider: castline-control
    consumers: [castline-worker]
  - id: checks-status
    endpoint: POST /v1/workers/{worker_id}/checks
    field: checks[].status
    kind: allowed
    value: [ok, fail]
    code: literal_error
    provider: castline-control
    consumers: [castline-worker]
  - id: checks-fix-max
    endpoint: POST /v1/workers/{worker_id}/checks
    field: checks[].fix
    kind: max_length
    value: 200
    code: string_too_long
    provider: castline-control
    consumers: [castline-worker]
  - id: answer-text-required
    endpoint: POST /v1/items/{item_id}/answer
    field: text
    kind: required
    value: true
    code: missing
    provider: castline-control
    consumers: [castline-gitops]
  - id: answer-text-min
    endpoint: POST /v1/items/{item_id}/answer
    field: text
    kind: min_length
    value: 1
    code: string_too_short
    provider: castline-control
    consumers: [castline-gitops]
  - id: answer-text-max
    endpoint: POST /v1/items/{item_id}/answer
    field: text
    kind: max_length
    value: 4000
    code: string_too_long
    provider: castline-control
    consumers: [castline-gitops]
```

Rules no tool checks:
- One claim per container life (worker). One unit per slot is enforced by the dispatcher.
- An item has at most two lost leases in a row before it is `stuck` (spec 265).
- The admission value is checked before the claim state, so a call with a wrong or missing value always gets 403 `claim_not_held`, never 404 or 409. The worker never logs the value.
- The outcome's `admission_value` must equal the header's; the report command checks it against the claim again.
- On a subscription no dollar or token cap may be set in the line repo's policy; on an API key the policy's `usd_per_day` equals the installed budget. Control hands out nothing otherwise.
- An answer is accepted only while `cplat needs --json` shows the item waiting for the owner.

### Errors

`service-python` provider (FastAPI):

```yaml
errors:
  status: 422
  body: {list: detail, field: loc, rule: type, message: msg}
  unlisted: {message: "control answered unexpectedly; retrying"}
```

401, 403, 404 and 409 answers carry `{"detail": {"code": "<code>", "message": "<one line naming what is missing or the item's state>"}}` with the codes listed above.

How the worker treats responses the contract does not list:
- A 5xx, an unlisted 4xx or a connection error counts as "control unavailable" and follows the timeouts below.
- A 422 or 409 `outcome_refused` is a bug in the worker: it logs the body and exits. The dispatcher's lease expiry then applies.

How `castline-ctl` and the host command treat them:
- 401, 403, 404 and 409: print the `message` as is and exit 2.
- Anything unlisted: print the `unlisted` message and exit 3.

### Timeouts

- Every worker call to control: connect 5 s, total 10 s, except the claim call (60 s total, since it runs the claim command and the admission step) and the outcome call (120 s total, since it runs the report command).
- Claim: every 15 s while the answer is 204. On failure, back off to at most 60 s. The worker is not ready until a claim call has been answered.
- Policy agreement: control may reuse the last `cplat dispatch status --json` for at most 60 s, so that the claim call stays within its 60 s. When that status cannot be read, the claim fails as when the claim command fails, and nothing is handed out.
- Token: the worker asks when fewer than 10 minutes are left. A failure is retried every 30 s. If the token expires before a fresh one arrives, the build goes on without pushes, and its outcome reports the last pushed head.
- Lease: 180 minutes per claim, no renewal. A build still running 5 minutes before `lease_expires_at` is ended by the worker, which sends no outcome and exits. The lease then runs out with no slot building, it counts as a loss (`usage unknown` for that unit in the ledger), and the next claim resumes from the last pushed checkpoint. A second loss in a row makes the unit `stuck` "slot lost twice".
- Outcome: retried every 30 s until accepted or until the claim's `lease_expires_at` passes; then the worker exits and the dispatcher's lease expiry applies.
- Control restart: the dispatcher rebuilds from its own state, GitHub and the run store, control reads the App's freeze comments from GitHub, and admission values are recomputed from the key. A worker whose call fails during the restart retries as above.
- Admission step to GitHub (permission check, freeze comment): 30 s per call, retried twice. A failure declines the item for now: it stays ready and is asked again at the next claim. While the run store is unreachable, status shows that and `castline check` fails that check.
- Control to GitHub and to `cplat`: 30 s per call (claim and report as above). When GitHub is down, control approves nothing new and mints no token.
- `castline-ctl` to control: 10 s, then exit 3 with "control did not answer within 10 s".

### Contract rules

Copy: `contract/001-m1-one-owner-s-server.json`, from plan `001-m1-one-owner-s-server` at `ika100/castline-gitops@9bc2233`. The repo's contract check reads it.

| Rule | Endpoint | Field | Kind | Value | Status | Code | Role |
|---|---|---|---|---|---|---|---|
| answer-text-max | POST /v1/items/{item_id}/answer | text | max_length | 4000 | 422 | string_too_long | provider |
| answer-text-min | POST /v1/items/{item_id}/answer | text | min_length | 1 | 422 | string_too_short | provider |
| answer-text-required | POST /v1/items/{item_id}/answer | text | required | True | 422 | missing | provider |
| checks-fix-max | POST /v1/workers/{worker_id}/checks | checks[].fix | max_length | 200 | 422 | string_too_long | provider |
| checks-status | POST /v1/workers/{worker_id}/checks | checks[].status | allowed | ["ok", "fail"] | 422 | literal_error | provider |
| checks-version-required | POST /v1/workers/{worker_id}/checks | sdlc_foundry_version | required | True | 422 | missing | provider |
| claim-worker-id-max | POST /v1/slots/claim | worker_id | max_length | 253 | 422 | string_too_long | provider |
| claim-worker-id-required | POST /v1/slots/claim | worker_id | required | True | 422 | missing | provider |
| outcome-admission-value-max | POST /v1/claims/{claim_id}/outcome | admission_value | max_length | 4096 | 422 | string_too_long | provider |
| outcome-schema | POST /v1/claims/{claim_id}/outcome | schema | allowed | [1] | 422 | literal_error | provider |
| outcome-values | POST /v1/claims/{claim_id}/outcome | outcome | allowed | ["ready-to-land", "done", "escalated", "unfinished", "usage-limit"] | 422 | literal_error | provider |

Errors: status 422; body `detail[]` of objects with `loc`, `type`, `msg`; the message shown: the provider's message at the field; responses the contract does not list: show "control answered unexpectedly; retrying".

### Notes for this repo

This is a follow-up to this repo's done spec 001, not a rebuild: build only the criteria of this spec. Files that change:
settings.py, status_view.py, ctl.py, install_check.py, api/worker.py (the policy agreement before a claim), the image's
SDLC_FOUNDRY_REF, docs/env-vars.md and docs/project-notes.md (CASTLINE_DAILY_BUDGET_USD is now read, for the comparison
only). Pace, stops, estimates and limit holds are the dispatcher's; control reads them only from `cplat ... --json`.

## Stories

As the owner of an install on a Claude subscription, I want the line to follow my plan's limits and to show them, so that no dollar estimate stops it and my own work keeps its share of the plan.

## Acceptance criteria

- **AC-002.1** Given a running server, when a signed-in admin calls GET /v1/status or runs `castline-ctl status` with or without `--json`, then it shows the Claude auth mode, the line state ("running", "paused" while units still run, "paused, drained" once nothing runs), each slot as idle or its unit and since when, every held, stuck or escalated unit with its reason, every hold on new hand-offs in `start_holds` with its reason and end time, the `budget` need while it is raised, the usage line of the auth mode only (api-key: `budget` with today's cost from the dispatcher's ledger against the daily budget, and `plan_usage` null; subscription: `plan_usage`, and `budget` null), and every credential that expires within 14 days with its date or "expiry unknown" (system AC-001.21, AC-001.17) (replaces AC-001.6)
- **AC-002.2** Given a subscription install, when status is read, then `plan_usage` is taken from the `plan` object of `cplat dispatch status --json` and shows the 5-hour window and the weekly usage in percent with the window stop, the weekly pace and target, both reset times, and the reading's age and source, where an estimate is marked "estimate" and a usage-limit hold "usage-limit message"; a window stop names the 5-hour reset, a weekly stop the weekly reset and a usage-limit hold its end time; and the text output shows no dollar figure (system AC-001.18, AC-001.19, AC-001.20, AC-001.21)
- **AC-002.3** Given a subscription install whose line repo has `budget.mode: plan`, when the pinned dispatcher holds starts for the window stop, the weekly pace, a usage limit or the first reading, then POST /v1/slots/claim answers 204 with its reason, with no reading yet exactly one of two ready units is handed out, no `budget` need is raised and no notification is sent, and claims are handed out again once the dispatcher's hold ends, without a restart, a call by the owner or any pace, limit or timer state in control (system AC-001.18, AC-001.19, AC-001.20)
- **AC-002.4** Given a slot's outcome, when it is posted, then its `readings` reach the pinned dispatcher unchanged and the next status shows them as the newest reading; and when the outcome is `usage-limit`, nothing is handed out until its `reset_at`, or for 60 minutes when that is null, the unit does not count as a lost attempt, and the next claim for it carries `resume` true with its branch and the reported `head_commit`; both are tested against the real `cplat` of the image, not a fake (system AC-001.19, AC-001.20)
- **AC-002.5** Given a subscription install whose only plan reading is older than 30 minutes and has no calibration, when two units are ready and both slots claim, then exactly one is handed out, the other claim answers 204 with the dispatcher's reason exactly as printed, and status lists the hold "plan usage unknown (waiting for the new reading)", no `budget` need is raised, and a still running usage-limit hold keeps both back; the image pins the first sdlc-foundry release that contains the fix of ika100/sdlc-foundry#1795 and no release up to v6.2.0 (system AC-001.20)
- **AC-002.6** Given the auth mode and the budget policy that `cplat dispatch status --json` shows for the line repo, when they disagree (subscription with `plan` null or with any daily, monthly or token cap; api-key with a `plan` object, or with a daily limit that is not the installed CASTLINE_DAILY_BUDGET_USD), then POST /v1/slots/claim answers 204 with the reason "budget policy does not match the install" and runs no claim command, running units run to their end, status lists that hold, and hand-offs continue within 2 minutes of the policy being corrected on main; control never writes the policy file (system AC-001.17, AC-001.18)
- **AC-002.7** Given `castline-ctl check`, when it runs, then it lists in one run every failing check, each with a one-line fix of at most 200 characters, and exits 1: the Claude auth mode setting (missing or not `subscription` or `api-key`; there is no default, and control still starts, is not ready and answers the check), the Claude credential of that mode, the GitHub App key, the App installed on each line repo, the run store setting present and the store private and writable by control, branch protection on main, secret scanning and push protection, the daily budget setting (api-key only), "budget policy" (the agreement of the criterion above, naming the exact `.platform/dispatch.yml` keys to set) and each worker's reported checks; with every check passing, also on a subscription without a daily budget, it prints "all checks passed" and exits 0 (system AC-001.22) (replaces AC-001.11)
- **AC-002.8** Given the behaviour built with this repo's spec 001 (admission and frozen issue text, claim and outcome transport, lease loss and restart, unit tokens, pause and resume, the daily USD budget of an api-key install, notifications, sign-in and answers), when the acceptance tests of its still active criteria run, then they pass with `CASTLINE_CLAUDE_AUTH` set (system AC-001.3, AC-001.4, AC-001.5, AC-001.7, AC-001.9, AC-001.12, AC-001.14, AC-001.16, AC-001.17) (guard)

## Non-goals

- Any pace, stop, estimate or limit rule of Castline's own: they are the dispatcher's.
- Writing the line repo's `.platform/dispatch.yml`: the owner changes it.

## Assumptions

- **A1** The pinned release is sdlc-foundry v6.3.0, the first one with the fix of ika100/sdlc-foundry#1795; castline-worker pins the same one (other option: a later release; affects AC-002.5).
- **A2** Behaviour added after spec 001 stays, also where the contract does not name it: the status field `slots[].worker_lost`, the outcome answer `503 checks_running`, a finished change that waits for the owner after an edit, answers that reach the worker through the issue's text, and `answer` on an item held before its build. Their tests stay green (other option: follow the contract to the letter and drop them; affects AC-002.1, AC-002.8).
- **A3** When this version reaches an install whose line repo still has the other mode's budget, hand-offs stop with the reason of AC-002.6 until the owner changes the file; the rollout therefore changes `.platform/dispatch.yml` right after the images, one environment at a time (other option: a period in which both modes are accepted; affects AC-002.6).

## Open questions

<!-- Only what may not be decided by default (spec 149): security or access, money, destroying or migrating data, or a request too ambiguous to build. Approval is refused while any is open. Strike answered ones (~~…~~) and fold the answer into the criteria. -->

<!-- Priority levels (spec 196) for the product-manager's PRIORITY line: P0 an outage, data loss, a security problem, or something that blocks all other work; P1 a normal bug or feature; the fallback when nothing signals urgency; P2 cosmetic, a convenience, or something with an easy workaround. A reason is "P<n>: <phrase>", one of: P0: outage, data loss, security problem, blocks all other work; P1: normal bug or feature; P2: cosmetic, convenience, easy workaround. -->

## Changelog

- 2027-01-02 created from the system plan, with its criteria (spec 147)
- 2027-01-02 approved
- 2027-01-02 draft: amend: AC-002.5 passes the dispatcher's reason through as printed
- 2027-01-02 approved
- 2027-01-02 building
- 2027-01-02 done
- 2027-01-02 correction C1 approved by the user: tests/acceptance/test_owner_calls.py (sha256 679561a01ac34338216e0c5afed66439e0e2d333b09d623a5f1d2c8dab99c221)
- 2027-01-02 correction C2 approved by the user: tests/acceptance/test_usage_limit_check.py (sha256 fd5bf0add71c579dbe8f0bfe5c1af7b824fb06a0d6c1669353cebc810948e190)
