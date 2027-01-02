---
spec_id: 001-control-runs-the-sdlc-foundry-dispatcher
title: Control runs the sdlc-foundry dispatcher for two remote slots, gates admission, carries claims and outcomes, mints
  unit tokens, owner API
status: done
priority: P1
shape: service-python
parent: ika100/castline-gitops:001-m1-one-owner-s-server
---

# 001 — Control runs the sdlc-foundry dispatcher for two remote slots, gates admission, carries claims and outcomes, mints unit tokens, owner API

## Problem

sdlc-foundry already turns an approved spec into shipped software, but only while a developer's laptop runs its dispatcher: nights and weekends pass unused, and work stops when the laptop closes. An owner who wants the backlog worked through around the clock has no safe way to do it today: no install, no isolation for workers that read text written by strangers, no stated list of what leaves the server, and no view of the server's own health. M1 is the thinnest line that changes this: one owner's server, a control service running the dispatcher, two worker slots, installed with one command, with the threat model written and tested, ending with a measured journey. It builds on sdlc-foundry specs 262 (unattended dispatcher), 263 (versioned public `cplat` JSON outputs), 264 (caller-raised holds) and 265 (remote slots), and talks to sdlc-foundry only through `cplat … --json` outputs and the plugins.

## System context

Slice of the system plan `001-m1-one-owner-s-server` in `ika100/castline-gitops` for `castline-control` (service-python). The system criteria and the contract below are binding: every criterion of this spec implements one of them and names it: `(system AC-<NNN>.<n>)`.

### System criteria

- **AC-001.2** Given an install where one or more required pieces are missing or wrong (Claude credential, GitHub App key or its installation on a repo, branch protection on main, secret scanning and push protection, the daily budget setting, the private sdlc-foundry run store setting or access to that store, outbound access to an allowlisted host), when the owner runs the install check, then it lists every missing piece in one run, each with a one-line fix, and exits non-zero; with every piece present it reports all checks passed and exits zero.
- **AC-001.3** Given an issue or spec in a repo on the line, when control decides whether to create a unit, then a unit is created only from an owner action that control verifies in GitHub (a spec approved on main, or a triage label applied by someone with write access), a label applied by someone without write access creates no unit, the unit's claim carries the issue text frozen at triage with its SHA-256, an edit of the issue after triage holds the unit and asks the owner (AC-001.12), and no worker ever reads the live issue.
- **AC-001.4** Given two units ready for the line, when the server runs unattended, then the sdlc-foundry dispatcher in control hands one unit to each of the 2 worker slots as its remote slots, each slot builds it with its pinned sdlc-foundry release in a fresh container used for that one unit only, and each unit ends as a pull request merged on green CI, escalated or held; a slot never holds two units at once, and no scheduler other than the dispatcher decides which unit runs on which slot.
- **AC-001.5** Given a slot building a unit, when its worker is killed or stops working, then the dispatcher notices the loss when the unit's lease runs out, 180 minutes after the hand-off with no renewal, so the loss is noticed at most 180 minutes late, and the unit is handed out once more; a slot whose unit is still building 5 minutes before its lease runs out ends that build itself and exits, so no unit is ever built by two slots at once, and the next slot resumes from the last checkpoint pushed to the unit's branch, losing at most the work since that checkpoint; reaching the lease limit counts as a loss; when that second attempt is also lost, the unit becomes the dispatcher's need of kind `stuck` with the reason "slot lost twice" and is not handed out again; an item that control's admission step declines before a hand-off does not count as an attempt; and when control itself is killed and restarts, the dispatcher rebuilds its state from GitHub and the run store, so that no started unit is lost or built twice.
- **AC-001.7** Given the threat model in the system repo, when the threat-model tests run in CI, then the model names what a hostile issue text and a stolen worker token could do, and tests show that a unit's token is refused for any repo outside that unit, for workflow file changes and for a push to main; that a slot's request to act on, or get a token for, an item it was not given (presenting another item's opaque admission value, or none) is refused by control; that a slot building a unit gets a fresh token from control before its current one expires; and that a change to a CI file cannot merge without the owner's CODEOWNERS review.
- **AC-001.8** Given a running server, when the owner asks control for status, then one view shows each slot (idle, or the unit it builds and since when), every held, stuck or escalated unit with its reason, the `budget` need while it is raised, the budget used today (from the dispatcher's ledger, including the cost each slot reported back) against the daily budget, and every credential that expires within 14 days with its expiry date (or "expiry unknown" when it cannot be read), both as readable text and as JSON.
- **AC-001.9** Given slots building units, when the owner pauses the line, then the dispatcher hands out no new unit, the running units run to their end, and no notification is sent (AC-001.12); status shows the line state at every moment: "running", "paused" while units still run, and "paused, drained" once nothing runs; when the owner resumes, ready units are handed out again and status shows "running".
- **AC-001.10** Given a daily budget in USD, when the cost of today's units, each reported back by its slot into the dispatcher's ledger, reaches it, then the dispatcher raises its need of kind `budget`, hands out no new unit, the running units run to their end, so the day's cost exceeds the budget by at most the cost of the units already running on the 2 slots, status shows the budget need (AC-001.8), the owner is notified of it once (AC-001.12), and the line resumes by itself at 00:00 UTC or when the owner raises the budget.
- **AC-001.12** Given a unit that sdlc-foundry holds, escalates or marks `stuck` (such as "slot lost twice"), a reached daily budget (the dispatcher's `budget` need), or a unit that Castline itself holds without the owner causing it (an issue edited after triage, raised as spec 264's need of kind `hold`), when the need is raised, then the owner receives one sdlc-foundry notification per item and reason through the configured channels, delivered from the server and naming the item and the reason, and a reached budget is notified once; a repeat of the same need for the same item and reason sends nothing more; the owner's pause of the line, a unit that starts and a unit that merges send no notification; and Castline sends no notification kind of its own.
- **AC-001.14** Given control's API for status, pause, resume and answer, when a caller tries to reach it from outside the cluster, then no connection is possible; when a caller inside the cluster calls any of the four without a GitHub sign-in, then it is refused with 401, and with a sign-in but without admin rights on the system repo it is refused with 403, in both cases with a message naming the missing sign-in or right and with the line state and every unit unchanged; a signed-in admin of the system repo gets the status view, changes the line state or answers a unit.
- **AC-001.16** Given a unit that was escalated or held waiting for the owner's answer, or a unit waiting for a hand-off while the line is paused or the `budget` need is raised (no unit is ever stopped mid-build by a pause or the budget), when its wait ends (the owner runs `castline answer <item> <text>` on the host, which passes the answer to the dispatcher in control, the line resumes, or the budget resets or is raised), then the unit continues on a new container from its branch on GitHub at the exact commit that the hand-off to the slot names, the slot gets everything it needs from the hand-off and reads nothing from the run store, the answer reaches the unit, and no step it had finished runs again; an answer for an item that waits for no answer is refused with a message naming the item's state, and nothing changes.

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
- `204`: no claim, with header `X-Castline-Reason` set to the dispatcher's `reason` (none ready, slots full, paused, budget, declined by admission).

`POST /v1/claims/{claim_id}/outcome`
- Request: the outcome document as the build command wrote it.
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

### Owner calls (provider castline-control; caller `castline-ctl` in the control pod, reached through the `castline` host command of castline-gitops)

`GET /v1/status`
- `200` `{schema: 1, line_state: "running"|"paused"|"paused, drained", slots: [{worker_id: str|null, state: "idle"|"building", claim_id: str|null, item_id: str|null, since: str|null, lease_expires_at: str|null}], needs: [{item_id: str|null, kind: "hold"|"escalation"|"stuck"|"answer"|"budget", reason: str, since: str, waits_for_answer: bool}], budget: {daily_usd: number, used_usd: number, usage_unknown: bool, resets_at: str, reached: bool}, credentials: [{name: str, expires_at: str|null, expiry_unknown: bool}]}`.
- `credentials` lists only those expiring within 14 days or with unknown expiry.
- `castline-ctl status` prints the same as text; `--json` prints this document.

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

Reasons Castline relies on, in sdlc-foundry's wording (A25): `slot lost twice` (`stuck` need), the `budget` need, and `issue edited after triage` (spec 264 `hold`, raised by control). Other reasons pass through unchanged.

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
- Token: the worker asks when fewer than 10 minutes are left. A failure is retried every 30 s. If the token expires before a fresh one arrives, the build goes on without pushes, and its outcome reports the last pushed head.
- Lease: 180 minutes per claim, no renewal. A build still running 5 minutes before `lease_expires_at` is ended by the worker, which sends no outcome and exits. The lease then runs out with no slot building, it counts as a loss (`usage unknown` for that unit in the ledger), and the next claim resumes from the last pushed checkpoint. A second loss in a row makes the unit `stuck` "slot lost twice".
- Outcome: retried every 30 s until accepted or until the claim's `lease_expires_at` passes; then the worker exits and the dispatcher's lease expiry applies.
- Control restart: the dispatcher rebuilds from its own state, GitHub and the run store, control reads the App's freeze comments from GitHub, and admission values are recomputed from the key. A worker whose call fails during the restart retries as above.
- Admission step to GitHub (permission check, freeze comment): 30 s per call, retried twice. A failure declines the item for now: it stays ready and is asked again at the next claim. While the run store is unreachable, status shows that and `castline check` fails that check.
- Control to GitHub and to `cplat`: 30 s per call (claim and report as above). When GitHub is down, control approves nothing new and mints no token.
- `castline-ctl` to control: 10 s, then exit 3 with "control did not answer within 10 s".

### Contract rules

Copy: `contract/001-m1-one-owner-s-server.json`, from plan `001-m1-one-owner-s-server` at `ika100/castline-gitops@6fa5f87`. The repo's contract check reads it.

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

### Provided by the system

The gitops part of this plan wires these for this repo; rely on them, do not ask for them again:

- env `CASTLINE_SYSTEM_REPO=ika100/castline-gitops`
- env `HTTPS_PROXY=http://castline-egress:3129`
- env `NO_PROXY=localhost,127.0.0.1`

### Notes for this repo

Builds only after the sdlc-foundry release with specs 262, 263, 264 and 265; pin that release in the image.
Reads sdlc-foundry only through `cplat ... --json` outputs, the claim and outcome documents of spec 265 and its
plugins, never its modules or state files. No Kubernetes API rights. `castline-ctl` ships in the control image and
calls http://localhost:8080 inside the pod; the owner reaches it with the `castline` host command of castline-gitops.

## Stories

<!-- As a <persona>, I want <goal>, so that <benefit>. -->

## Acceptance criteria

- **AC-001.1** Given a repo on the line, when the dispatcher's admission step asks control about an item before a hand-off, then control approves it with an opaque admission value only for a spec approved on main or an issue whose triage label was applied by a user GitHub reports with write, maintain or admin permission, and declines every other item, so that it gets no claim, takes no slot and counts as no attempt; at triage control's GitHub App writes the issue's title and body with their SHA-256 and control's signature as a freeze comment on the issue itself, and for an approved issue control supplies the text of that comment as the claim's issue text (system AC-001.3, AC-001.5)
- **AC-001.2** Given an admitted issue item, when its live title or body no longer matches the SHA-256 in the App's freeze comment, or that comment is gone or its signature no longer verifies, then control raises one spec 264 need of kind `hold` with the reason "issue edited after triage" for that item, every later claim for it still carries only the frozen text, and a freeze comment not authored by control's App is ignored (system AC-001.3, AC-001.12)
- **AC-001.3** Given admitted items and the line running, when a worker calls POST /v1/slots/claim, then control runs the dispatcher's claim command and answers 200 with the claim document unchanged, or 204 with the dispatcher's reason when it prints `"claim": null`; when a worker calls POST /v1/claims/{claim_id}/outcome, control runs the dispatcher's report command with the outcome unchanged; control chooses no item and keeps no lease, retry or liveness state and no scheduler of its own (system AC-001.4)
- **AC-001.4** Given a slot whose worker is killed or stops working, when the claim's lease runs out (control asks the claim command for 180 minutes on every claim, with no renewal), then the dispatcher hands the unit out once more, from the last checkpoint pushed to its branch, and a second loss becomes its `stuck` need with the reason "slot lost twice"; when control is killed and restarts, the dispatcher rebuilds from GitHub and the run store named by CPLAT_RUNS_REPO, control rebuilds its admissions from GitHub (its App's freeze comments, labels and branches), no started unit is lost or built twice, and only control holds the run store credential (system AC-001.5)
- **AC-001.5** Given a claim handed to a slot, when the slot calls POST /v1/claims/{claim_id}/token with that claim's admission value, then control answers 201 with a GitHub App installation token for exactly that unit's repos (never the run store or the system repo) with contents, pull requests and actions write, checks, statuses and metadata read, no workflows and no administration, valid at most 1 hour; a token or outcome call for a claim the slot was not given, presenting another item's admission value or none, or for a claim no longer open gets 403 claim_not_held and changes nothing (system AC-001.7)
- ~~**AC-001.6**~~ superseded by AC-002.1 on 2027-01-02: Given a running server, when a signed-in admin calls GET /v1/status or runs `castline-ctl status` with or without `--json`, then it shows the line state ("running", "paused" while units still run, "paused, drained" once nothing runs), each slot as idle or its unit and since when (from the dispatcher's remote-slot state), every held, stuck or escalated unit with its reason, the `budget` need while it is raised, today's spend from the dispatcher's ledger including each slot's reported cost against the daily budget in USD, and every credential that expires within 14 days with its date or "expiry unknown" (system AC-001.8, AC-001.9)
- **AC-001.7** Given an admin's POST /v1/line/pause or /resume, when control passes it to the dispatcher, then pause hands out no new claim while running units run to their end and sends no notification, and resume hands ready units out again; given the daily budget setting passed to the dispatcher, reaching it in the ledger raises the dispatcher's `budget` need and hands out no new claim while running units run to their end, so the day's cost exceeds the budget by at most the cost of the units running on the 2 slots, until 00:00 UTC or a raised budget; control keeps no line or budget state of its own and never stops a running unit (system AC-001.9, AC-001.10)
- **AC-001.8** Given the configured notification channel (`github` or `slack` alike), when control starts, then it writes sdlc-foundry's notify.yaml for that channel with the events `stuck`, `hold` and `budget` enabled (other events of sdlc-foundry such as `escalation` and `answer` may also be enabled), with no event enabled that makes the owner's pause, a unit's start or a merge notify, and with no notification kind of control's own; the delivery itself, one notification per item and reason, is sdlc-foundry's behaviour (its spec 264 tests and drills D1 and D5 of the M1 journey) and is not tested by this repo (system AC-001.12)
- **AC-001.9** Given the calls status, pause, resume and answer, when a caller sends no GitHub bearer token it gets 401 github_signin_missing, and with a token of a user without admin on the system repo 403 admin_required, each naming what is missing and leaving the line state and every unit unchanged; a signed-in admin of the system repo is served (system AC-001.14)
- **AC-001.10** Given a unit escalated or held waiting for the owner, when an admin's POST /v1/items/{item_id}/answer reaches control, then control passes the text to the dispatcher's answer for that item, which commits it to the unit's branch, and answers 200, and the next claim for the item names that branch and the commit to resume from; an answer for an item waiting for no answer gets 409 not_waiting naming the item's state and nothing changes (system AC-001.16)
- ~~**AC-001.11**~~ superseded by AC-002.7 on 2027-01-02: Given `castline-ctl check`, when it runs, then it lists in one run every failing check (GitHub App key, App installed on each line repo, the run store setting present and the store private and writable by control, branch protection on main, secret scanning and push protection, the daily budget setting, and each worker's reported Claude credential and allowlisted-host checks), each with a one-line fix, and exits 1; with every check passing it prints "all checks passed" and exits 0 (system AC-001.2)

## Non-goals

## Assumptions

<!-- Spec 149: decisions taken by default, approved with the spec. One bullet each: - **A1** <the decision> (other option: <…>; affects AC-…). A revised one is struck through (~~…~~), never deleted. -->

## Open questions

<!-- Only what may not be decided by default (spec 149): security or access, money, destroying or migrating data, or a request too ambiguous to build. Approval is refused while any is open. Strike answered ones (~~…~~) and fold the answer into the criteria. -->

<!-- Priority levels (spec 196) for the product-manager's PRIORITY line: P0 an outage, data loss, a security problem, or something that blocks all other work; P1 a normal bug or feature; the fallback when nothing signals urgency; P2 cosmetic, a convenience, or something with an easy workaround. A reason is "P<n>: <phrase>", one of: P0: outage, data loss, security problem, blocks all other work; P1: normal bug or feature; P2: cosmetic, convenience, easy workaround. -->

## Changelog

- 2026-12-24 created from the system plan, with its criteria (spec 147)
- 2026-12-24 approved
- 2026-12-24 building
- 2026-12-25 draft: amend: AC-001.8 narrowed to what control writes
- 2026-12-25 amended AC-001.8 to control-only behaviour (owner's decision): for github and slack alike control writes a notify.yaml enabling stuck, hold and budget and nothing that makes pause, start or merge notify; delivery once per item and reason is left to sdlc-foundry spec 264 and M1 drills D1 and D5
- 2026-12-25 approved; the old plan is plan.v1.md
- 2026-12-25 building
- 2026-12-25 done
- 2027-01-02 AC-001.6 superseded by AC-002.1
- 2027-01-02 AC-001.11 superseded by AC-002.7
