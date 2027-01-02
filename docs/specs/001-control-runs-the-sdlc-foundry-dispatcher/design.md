# Design — 001 Control runs the sdlc-foundry dispatcher for two remote slots

## Decisions

- **Control is a thin adapter around `cplat`; the dispatcher decides everything** (AC-001.3, AC-001.7). Every worker
  and owner call becomes one `cplat` subprocess of the pinned sdlc-foundry release (v6.0.0, the first release with
  specs 262 to 265): `dispatch claim`, `dispatch report-claim`, `dispatch status --json`, `needs --json`,
  `dispatch pause --drain`, `dispatch resume`, `dispatch answer`, `dispatch hold`, `notify --once`. Control keeps no lease,
  retry, line, budget or liveness state. Its only own data are a display map `claim_id -> worker_id` (kept in
  `slot-labels.json`), the start of each wait for a pull request's checks (in memory) and a 60 s cache of owner sign-in checks.
- **Control never runs `cplat dispatch start`.** The loop would start local units inside the control pod. The work a
  cycle does for remote claims already happens in the verbs control calls: `claim` and `report-claim` expire leases,
  advance landings and publish needs (spec 265), and `dispatch status` expires and publishes too. A 60 s ticker in
  control calls `dispatch status --json`, so a lost lease is found within 60 s of its expiry even while no worker calls
  (AC-001.4). The ticker chooses no item and starts nothing, so it is no scheduler.
- **Pause is `cplat dispatch pause --drain`.** A plain `pause` stops a running local unit at its next stop; `--drain`
  is the mode the spec describes: no new claim, running units run to their end (AC-001.7). `line_state` is derived
  per request: `paused` null → `running`; non-null with a building remote claim → `paused`; else `paused, drained`.
- **One served line repo per control instance (`CASTLINE_REPOS`, comma-separated; the first is served).** The
  dispatcher's state, slots, ledger and daily budget are per repository (`--repo DIR`). One daily budget, one status
  `budget` object and two slots across several repos would need control to hold budget or slot state, which AC-001.7
  forbids. The system wires the variable as a list; control serves the first and warns about the rest.
- **The daily budget setting is the line repo's committed `.platform/dispatch.yml`** (`slots: 2`,
  `budget.usd_per_day`). The dispatcher reads it from control's clone; the ticker fast-forwards the clone every 60 s,
  so "the owner raises the budget" is a merged change of that file. The pod runs with `TZ=UTC`, so the dispatcher's
  local day ends at 00:00 UTC (AC-001.7).
- **The dispatcher's state lives on a writable emptyDir** (`CASTLINE_STATE_DIR`, default `/var/lib/castline`;
  `XDG_STATE_HOME` of every `cplat` call is `<state>/xdg-state`; a second emptyDir holds `XDG_CONFIG_HOME`,
  `/etc/castline/config`). There is no persistent volume: control keeps no state of its own and rebuilds after a restart
  from GitHub and the run store (AC-001.5). At startup control writes `sdlc-foundry/notify.yaml` under
  `XDG_CONFIG_HOME` from `CASTLINE_NOTIFY`. One replica, `Recreate` strategy (gitops task g1).
- **Admission is a command in the image, `castline-admit`** (spec 265's `--admit CMD`). Control passes
  `--admit castline-admit` on every claim. It reads the request on stdin, answers on stdout, and never fails on a
  GitHub error: after two retries (30 s each) it declines with reason `github unavailable`, so the item stays ready and
  counts as no attempt (AC-001.1, Timeouts).
- **Admission value = HMAC, recomputed, never stored** (AC-001.1, AC-001.5, restart rule "recomputed from the key").
  `value = hex(HMAC-SHA256(K_adm, "castline-admission-v1\n<owner/name>\n<item key>"))`, item key `issue-<N>` or
  `spec-<NNN>`. A claim id is `<unit>-<8 hex>` and a unit is `<item key>.<n>`, so control recomputes the expected value
  from the claim id alone. ADR: `admission-values-and-freeze-comments`.
- **Keys derive from the GitHub App private key**, no extra secret: `K_adm = HMAC-SHA256(sha256(pem), "castline-admission-v1")`,
  `K_frz = HMAC-SHA256(sha256(pem), "castline-freeze-v1")`. Rotating the App key invalidates the admission values of
  open claims (their reports are refused, the lease expiry applies) and every freeze comment (each frozen issue is held
  once); the runbook says to rotate while the line is paused and drained.
- **The freeze lives on GitHub**: a comment by control's App on the issue (Data below) plus the label
  `castline-frozen`. The label records that a freeze existed, so a deleted comment is detected without control state
  (AC-001.2). A comment counts only when `performed_via_github_app.id == CASTLINE_GITHUB_APP_ID` and its signature
  verifies; any other is ignored. A writer re-freezes by removing `castline-frozen` and applying `triaged` again.
- **Triage time = the first admission after the newest `triaged` label event.** The label is applied by a person;
  control freezes the text when the dispatcher first asks about the issue. A label applied by a bot account is not a
  writer (GitHub reports no collaborator permission for it) and declines.
- **The `issue edited after triage` hold is raised with `cplat dispatch hold issue-<N> --reason "issue edited after triage"`**
  (spec 264). Detection runs at each admission and in the ticker's sweep of open issues labelled `castline-frozen`.
  Spec 264 dedups the same item and reason, so the owner is notified once. To keep a cleared hold from coming back on
  the next sweep, control's App writes a signed "held" marker comment naming the live SHA-256 it held for; a live text
  with a marker already holds nothing again. After a clear, claims carry the frozen text (the admission answer's `issue`).
- **Delivery of notifications is sdlc-foundry's; control only writes `notify.yaml`** (AC-001.8). At startup
  (`create_app` with `background=True`, before the lifespan starts anything) `notify_config.write_notify_config` writes
  `$XDG_CONFIG_HOME/sdlc-foundry/notify.yaml` from `CASTLINE_NOTIFY`. For `github` and `slack` alike `stuck`, `hold`
  and `budget` are `instant` on the configured channel (`escalation`, `answer` and sdlc-foundry's other instant kinds
  may be on too); every event key is one of sdlc-foundry's own kinds, so control adds no kind of its own; and no kind
  that fires on the owner's pause, a unit's start or a merge (sdlc-foundry has no pause or start kind; `run-done` and
  `done-on-its-own` report a finished unit) is enabled on any channel. The dispatcher sends `budget`, `stuck` and `hold`
  in its own passes (claim, report, status), and the ticker runs `cplat notify --once --repo-dir <clone of the line
  repo's system repo>` (its `gitops_apps[0]`) for `escalation` and `answer`. Control builds no message and has no
  channel code. One notification per item and reason is sdlc-foundry's behaviour (its spec 264 tests, M1 drills D1 and
  D5); this repo tests the file control writes, not the delivery.
- **`item_id` in the API is `<owner/name>#<N>` for an issue and `<owner/name>:spec-<NNN>` for a spec**, built from
  `items[].object` (`repo` plus `issue` or `spec`) of `cplat needs --json` and from the claim's `repo` and `item`. The
  contract's "as `cplat needs --json` shows it" names the source; the needs `id` itself (`hold:<repo>:<key>:<hash>`)
  changes with the reason and could not address an item in a slot. The contract's own example (`owner/repo#12`) is this form.
- **A report that outlives the HTTP deadline is not killed.** `report-claim` lands a `ready-to-land` pull request in the
  foreground, which can outlast the 120 s worker timeout. Control waits 110 s, then answers 503 `dispatcher_busy` and
  lets the process run on; the worker's retry gets `already reported` (the record left `out` at booking). Every other
  `cplat` call is killed at its deadline.
- **`cplat` runs with a fresh App installation token as `GH_TOKEN`**, scoped to the line repo, the run store and the
  line repo's system repo (only where the App is installed on it), minted by control and cached until 10 minutes before expiry. git inside `cplat` uses
  `gh auth git-credential` through `GIT_CONFIG_*` variables, so no token lands in a `.git/config`. Only control holds
  the App key and the run store access (AC-001.4).
- **The image bundles the pinned release.** The Dockerfile clones `ika100/sdlc-foundry` at `v6.0.0` into
  `/opt/sdlc-foundry`, sets `CPLAT_PLATFORM`, installs `git`, `gh`, `uv`, Node and the Claude CLI (the claim command's
  premise check makes model calls), and warms `cplat`'s uv environment at build time so no PyPI fetch happens at run
  time. The Dockerfile is a skeleton file; this is a deliberate deviation recorded in `docs/project-notes.md`, and a
  `/platform:update` review branch must keep it. ADR: `control-bundles-pinned-sdlc-foundry`.
- **Seams for tests:** every subprocess goes through a `Runner` protocol and every GitHub call through one
  `httpx.Client`; `create_app(...)` takes both, so acceptance tests use a fake runner and `httpx.MockTransport` and
  never reach GitHub or `cplat`. Acceptance tests keep their fixtures in their own files; `tests/conftest.py` belongs
  to the coders (contract fixtures).

ADRs (no shell in this run; the orchestrator creates them):

- `cplat adr add control-bundles-pinned-sdlc-foundry --decision "castline-control bundles one pinned sdlc-foundry release in its image and talks to it only through cplat --json outputs, the claim and outcome documents and the admission command; it never runs the dispatcher loop"`
- `cplat adr add admission-values-and-freeze-comments --decision "Admission values are HMACs of repo and item key, recomputed from a key derived from the GitHub App key; frozen issue text lives in a signed App comment plus the castline-frozen label, so control keeps no admission state"`

## Modules

All under `src/castline_control/`.

| Module | Responsibility | New / changed |
|---|---|---|
| `settings.py` | `Settings` from env (pydantic-settings); `missing()` lists unset required keys | new |
| `errors.py` | `ApiError(status, code, message)` and its handler → `{"detail": {"code", "message"}}` | new |
| `worker_reports.py` | store and read worker check reports (`<state>/workers/<worker_id>.json`) | new |
| `slot_labels.py` | `claim_id -> worker_id` for the display (thread-safe, kept in a file) | new |
| `landing.py` | keeps a finished change with its worker until its pull request's checks have ended | new |
| `runner.py` | `Runner` protocol, `SubprocessRunner` (timeouts, env, detach on deadline) | new |
| `cplat.py` | typed wrappers of the `cplat` verbs; env for each call | new |
| `repo_sync.py` | clone and fast-forward the line repo and its system repo | new |
| `github_app.py` | App JWT, installation tokens (control's and a unit's), GitHub REST with timeouts and retries, user admin check | new |
| `keys.py` | key derivation, admission value, constant-time compare, claim id → item key | new |
| `freeze.py` | build, parse, sign and verify freeze and held-marker comments; `issue_sha256` | new |
| `admission.py` | the admission decision, the freeze, the edit check and hold; the sweep | new |
| `admit_cli.py` | `castline-admit`: stdin JSON → `admission.decide` → stdout JSON | new |
| `worker_auth.py` | worker bearer check; admission header check | new |
| `api/worker.py` | `POST /v1/slots/claim`, `/v1/claims/{claim_id}/outcome`, `/v1/claims/{claim_id}/token`, `/v1/workers/{worker_id}/checks` | new |
| `owner_auth.py` | GitHub sign-in and admin check (60 s cache by token hash) | new |
| `items.py` | `item_id` parse/format; item state for `not_waiting` | new |
| `status_view.py` | the status document from `dispatch status`, `needs`, worker reports and credentials | new |
| `api/owner.py` | `GET /v1/status`, `POST /v1/line/pause`, `/v1/line/resume`, `/v1/items/{item_id}/answer` | new |
| `install_check.py` | the checks of AC-001.11 | new |
| `api/check.py` | `GET /v1/check` | new |
| `ticker.py` | 60 s background thread: sync, `dispatch status`, freeze sweep, `notify --once` | new |
| `ctl.py` | `castline-ctl` (status, pause, resume, answer, check) | new |
| `main.py` | `create_app(...)`, routers, lifespan (sync, ticker), `/ready`; `app = create_app()` | changed |

## Configuration

| Variable | Required | Meaning |
|---|---|---|
| `CASTLINE_REPOS` | yes | comma-separated `owner/name` line repos; the first is served |
| `CASTLINE_NOTIFY`, `SLACK_WEBHOOK_URL` | no | `github` or `slack`; control writes `notify.yaml` from it at startup; the webhook (slack only) is passed to `cplat`, never written to the file |
| `CASTLINE_DAILY_BUDGET_USD` | no | set by the system; control does not read it (AC-001.7) |
| `CASTLINE_SYSTEM_REPO` | yes (provided) | the system repo whose admins are owners; never in a unit token |
| `CPLAT_RUNS_REPO` | yes | the private sdlc-foundry run store; passed to `cplat`, never in a unit token |
| `CASTLINE_GITHUB_APP_ID` | yes | the App id |
| `CASTLINE_GITHUB_APP_PRIVATE_KEY` | yes | the App key (PEM) |
| `CASTLINE_WORKER_AUTH` | yes | the shared worker bearer value |
| `CLAUDE_CODE_OAUTH_TOKEN` | yes | the dispatcher's own model calls (premise check); passed to `cplat` |
| `CASTLINE_CLAUDE_EXPIRES_AT` | no | RFC 3339 expiry of control's Claude credential; unset = "expiry unknown" |
| `CASTLINE_STATE_DIR` | no, `/var/lib/castline` | emptyDir root: `xdg-state/`, `clones/`, `workers/`, `outcomes/` |
| `CASTLINE_TICK_SECONDS` | no, `60` | ticker period |
| `XDG_CONFIG_HOME` | no | where control writes `sdlc-foundry/notify.yaml` (writable emptyDir) |
| `CPLAT_SLACK_WEBHOOK_<CHANNEL>`, `CPLAT_SMTP_PASSWORD` | no | sdlc-foundry's channel secrets, passed through |

Missing required keys: `/ready` answers 503 `{"status": "not ready", "missing": [...]}`; `/health` stays 200; no
background work starts.

## Contract

The spec's Contract section is binding; this adds only what it leaves open. All error bodies of 401/403/404/409 and
the new 503 are `{"detail": {"code": str, "message": str}}`. 422 is FastAPI's native body.

### Worker calls

Order of checks on every worker call: bearer (`401 worker_auth`, message `worker authentication missing or wrong`),
then body validation (422), then the admission header on claim calls.

`POST /v1/slots/claim` body `{worker_id: str (1..253)}`:
- runs `cplat dispatch claim --lease 180 --admit castline-admit --repo <clone>`, one at a time, stopped after 600 s.
- the worker waits at most 55 s, then gets `503 dispatcher_busy`; the command runs on and the next worker that asks gets
  its result (`claim_desk.py`), because a stopped claim leaves its item reserved for the whole lease.
- exit 0, document with `claim_id` → record `claim_id -> worker_id`; `200`, the stdout bytes unchanged, `application/json`.
- exit 0, `"claim": null` → `204`, header `X-Castline-Reason: <reason>` (one line, non-ASCII replaced by `?`).
- exit ≠ 0 or stopped → `503 dispatcher_failed`, message the `ERROR:` line without the prefix, or `the claim command did not finish within 600 s`.

`POST /v1/claims/{claim_id}/outcome` body: the outcome document. Model fields checked: `schema: Literal[1]`,
`outcome: Literal["ready-to-land","done","escalated","unfinished","usage-limit"]`, `admission_value: str | None (≤ 4096)`,
`claim_id: str`; extra fields allowed; the raw request body is what `cplat` gets.
1. header missing → `403`; `claim_id` not of the form `<key>.<n>-<8 hex>` → `403`; header ≠ recomputed value → `403`;
   body `admission_value` ≠ header or body `claim_id` ≠ path → `403`. Code `claim_not_held`, message
   `this slot does not hold claim <claim_id>` (the same text in every case).
   `ready-to-land`: `503 checks_running` while a check of the pull request still runs (at most 30 minutes), then the
   look at the issue's text and hold; a held item is reported as `escalated`.
2. write the body to `<state>/outcomes/<claim_id>.<n>.json`, run `cplat dispatch report-claim <file> --repo <clone>`.
3. exit 0 and a line `already reported: …` → `200 {"result": "already reported"}`; exit 0 → `200 {"result": "reported"}`;
   exit 3 → `200 {"result": "stale"}`; exit 1 with `unknown claim` or `admission value of … does not match` →
   `403 claim_not_held`; other exit 1 → `409 outcome_refused`, message the `ERROR:` line without the prefix;
   still running after 110 s → `503 dispatcher_busy` (`the report is still running; retry`), the process is left running.

`POST /v1/claims/{claim_id}/token` body `{worker_id: str (1..253)}`:
1. header missing → `403`; run `cplat dispatch status --json`; the claim must be in `slots.remote[]` with
   `phase: "building"` and `lease_expires_at` in the future, and the header must equal the recomputed value; else `403 claim_not_held`.
2. repo = the status `repo`; if it equals `CPLAT_RUNS_REPO` or `CASTLINE_SYSTEM_REPO` → `500` (configuration error, logged).
3. `POST /app/installations/{installation of repo}/access_tokens` with `{"repositories": [name], "permissions":
   {"contents": "write", "pull_requests": "write", "actions": "write", "checks": "read", "statuses": "read", "metadata": "read"}}`.
4. `201 {"token", "expires_at", "repos": ["owner/name"], "permissions": {…as sent}}`. GitHub error or timeout → `503 github_unavailable`.

`POST /v1/workers/{worker_id}/checks` (path `worker_id` 1..253): body as the contract; `checks[].fix` ≤ 200;
stored with `received_at`; `204`.

### Owner calls

`Authorization: Bearer <token>`; check order:
1. header missing, not `Bearer`, or empty → `401 github_signin_missing`, `GitHub sign-in missing: send Authorization: Bearer <GitHub token>`.
2. `GET /user` with the token: 401 → `401 github_signin_missing`, `GitHub did not accept the sign-in token; sign in again`.
3. `GET /repos/<CASTLINE_SYSTEM_REPO>` with the token: `permissions.admin` true → served; 404 or false →
   `403 admin_required`, `<login> lacks admin rights on <system repo>`.
4. GitHub unreachable → `503 github_unavailable`. Nothing is run before the check passes.

`GET /v1/status` → the contract document, built as:

| Field | Source |
|---|---|
| `line_state` | `dispatch status`.`paused` and building `slots.remote[]` (Decisions) |
| `slots` | `slots.total` rows, slot `n` = the building claim with `slot == n` (`state: building`, `claim_id`, `item_id` = `<repo>#<N>` or `<repo>:<spec item>`, `since` = `claimed_at`, `lease_expires_at`, `worker_id` from `slot_labels` or null), else `idle` with nulls; times converted to UTC `Z` |
| `needs` | `cplat needs --json` `items[]` of kind `hold`, `escalation`, `stuck`, `answer`, `budget` whose `object.repo` is the line repo (budget: any); `item_id` from `object` (null for budget), `reason`, `since`, `waits_for_answer` = kind in (`escalation`, `answer`) |
| `budget` | `daily_usd` = `cost.limit_usd` (0 when null), `used_usd` = `cost.used_usd`, `usage_unknown` = `tokens.unknown` non-empty, `resets_at` = next 00:00 UTC, `reached` = a `budget` need is present or `used_usd >= daily_usd > 0` |
| `credentials` | `claude credential (control)` from `CASTLINE_CLAUDE_EXPIRES_AT`; `claude credential (<worker_id>)` from each stored report; listed when `expires_at` is null (`expiry_unknown: true`) or within 14 days |

A `cplat` failure in status → `503 dispatcher_failed`.

`POST /v1/line/pause` → `cplat dispatch pause --drain`; `/resume` → `cplat dispatch resume`; then the derived
`line_state`: `200 {"line_state": …}`.

`POST /v1/items/{item_id:path}/answer` body `{text: str (1..4000)}`:
1. `item_id` not `<owner/name>#<N>` or `<owner/name>:spec-<NNN>`, another repo than the line repo, a spec without
   `docs/specs/<NNN>-*` in the clone, or an issue GitHub reports 404 for → `404 unknown_item`, `unknown item <item_id>`.
2. not waiting (no need of kind `escalation` or `answer` for it) → `409 not_waiting`,
   `item <item_id> is <state>, it waits for no answer`, state the first of: `building` (a building claim),
   `held: <reason>` (a `hold` need), `stuck` (a `stuck` need), `waiting for the budget` (a `budget` need),
   `ready` (in `queue`), else `not waiting`.
3. `cplat dispatch answer <#N | spec-NNN> --answer <text> --repo <clone>`, deadline 120 s (not killed when the ctl
   gives up at 10 s); exit 0 → `200 {"item_id", "state": "answered"}`; exit ≠ 0 → `503 dispatcher_failed`.

`GET /v1/check` → `200 {"passed", "checks": [{name, status, fix}]}`, in this order (fix ≤ 200 characters):

| name | ok when | fix when failing |
|---|---|---|
| `github app key` | App JWT → `GET /app` 200 | `set CASTLINE_GITHUB_APP_ID and CASTLINE_GITHUB_APP_PRIVATE_KEY to the App's id and a current private key` |
| `app installed on <repo>` | `GET /repos/<repo>/installation` 200, for the line repo and the run store | `install the GitHub App on <repo>` |
| `run store setting` | `CPLAT_RUNS_REPO` set | `set CPLAT_RUNS_REPO to the private run store owner/name` |
| `run store private` | `GET /repos/<store>` `private: true` | `make <store> private` |
| `run store writable` | the installation's `permissions.contents == "write"` and the store in its repositories | `grant the App Contents: write on <store>` |
| `branch protection on main` | `GET /repos/<line>/branches/<default>/protection` 200 | `protect <default> of <line>: require pull requests and status checks` |
| `secret scanning and push protection` | `security_and_analysis.secret_scanning.status` and `.secret_scanning_push_protection.status` both `enabled` | `enable secret scanning and push protection on <line>` |
| `daily budget setting` | `cplat dispatch status --json` succeeds and `cost.limit_usd > 0` | `set budget.usd_per_day in .platform/dispatch.yml of <line>` (or the `cplat` error's first line) |
| `claude credential (control)` | `CLAUDE_CODE_OAUTH_TOKEN` set | `set CLAUDE_CODE_OAUTH_TOKEN from claude setup-token` |
| `<worker_id>: <name>` | each stored worker check, as reported | the worker's `fix` |
| `worker reports` | at least one stored report | `start the workers; each reports its checks when it starts` |

`passed` = every status `ok`.

### `castline-admit` (spec 265 admission step)

Input/output as spec 265. Decision per request:
- `kind: "ship"`: `GET /repos/<repo>/contents/docs/specs/<spec>/spec.md?ref=<default>`; front matter `status` in
  (`approved`, `building`) → admit with the value, no `issue`; else decline `spec <spec> is not approved on main`.
- `kind: "fix"`: the newest `labeled` event of `triaged` (`GET /repos/<repo>/issues/<N>/events`, all pages); its actor's
  `GET /repos/<repo>/collaborators/<login>/permission` `role_name` in (`admin`, `maintain`, `write`) → continue; else
  decline `triage label on #<N> was not applied by a writer`.
  - no valid App freeze comment newer than that event and no label `castline-frozen` → write the freeze comment,
    add the label, admit with `issue` = the frozen text.
  - a valid freeze comment: live `issue_sha256(title, body)` ≠ frozen → `edited(…)` (below); admit with the frozen text.
  - label `castline-frozen` but no valid freeze comment → `edited(…)`; decline `the freeze comment of #<N> is gone or
    invalid; remove castline-frozen and apply triaged again to re-freeze`.
- any GitHub failure after two retries → decline `github unavailable`. Output is always one JSON object, exit 0.

`edited(issue, live_sha)`: unless a valid held marker for `live_sha` exists → `cplat dispatch hold issue-<N> --reason
"issue edited after triage"` and write the held marker.

```python
# admission.py
@dataclass(frozen=True)
class Verdict: admit: bool; value: str | None = None; issue: dict[str, str] | None = None; reason: str | None = None
def decide(request: dict[str, Any], gh: GitHubApp, cplat: Cplat, keys: Keys) -> Verdict
def sweep(repo: str, gh: GitHubApp, cplat: Cplat, keys: Keys) -> list[int]   # issues held this pass
# keys.py
def derive(pem: str) -> Keys                                # Keys(admission: bytes, freeze: bytes)
def admission_value(keys: Keys, repo: str, item_key: str) -> str
def item_key_of_claim(claim_id: str) -> str | None          # "issue-12.3-5f2a9c1e" -> "issue-12"
def same(a: str | None, b: str | None) -> bool              # hmac.compare_digest, None never equal
# freeze.py
def issue_sha256(title: str, body: str) -> str              # sha256((title + "\n" + body).encode()).hexdigest()
def freeze_comment(keys: Keys, repo: str, number: int, title: str, body: str, at: str) -> str
def parse_freeze(keys: Keys, comment_body: str) -> Frozen | None     # None when absent, malformed or bad signature
def held_marker(keys: Keys, repo: str, number: int, live_sha: str) -> str
def parse_held(keys: Keys, comment_body: str) -> str | None          # the live sha it held for
```

### `castline-ctl`

`castline-ctl status [--json] | pause | resume | answer <item_id> <text> | check`. Calls `http://localhost:8080`
(override `CASTLINE_CONTROL_URL`) with `Authorization: Bearer $CASTLINE_GITHUB_TOKEN` (the `castline` host command of
castline-gitops sets it), total timeout 10 s, `item_id` percent-encoded (`safe=""`).
- 2xx: `status --json` prints the document; `status` prints the text below; `pause`/`resume` print `line: <state>`;
  `answer` prints `answered: <item_id>`; `check` prints one `ok    <name>` / `fail  <name>` line per check, each failing
  one followed by `      fix: <fix>`, then `all checks passed` when `passed`; exit 0, `check` exit 1 when not `passed`.
- 401, 403, 404, 409: print `detail.message`, exit 2. Anything else: `control answered unexpectedly; retrying`, exit 3.
  Timeout or connection error: `control did not answer within 10 s`, exit 3.

Status text:

```
line: running
slot 1: idle
slot 2: building owner/repo#12 since 2026-12-24T10:00:00Z (lease until 13:00:00Z, worker castline-worker-1)
        or, when its worker is lost: slot 2: waiting owner/repo#12: its worker castline-worker-1 is gone; handed out again after 13:00:00Z
needs:
  escalation owner/repo#14: <reason> (since 2026-12-24T09:00:00Z; answer: castline answer owner/repo#14 <text>)
  budget: <reason> (since …)
budget: $3.20 of $20.00 today, resets 2026-12-25T00:00:00Z[, the cost of some work was not reported][, reached]
credentials:
  claude credential (castline-worker-1): expires 2027-01-02T00:00:00Z
  claude credential (control): expiry unknown
```

`needs: none` and `credentials: none` when empty.

### `create_app`

```python
def create_app(settings: Settings | None = None, *, runner: Runner | None = None,
               http: httpx.Client | None = None, clock: Callable[[], datetime] | None = None,
               background: bool = True) -> FastAPI
# Runner protocol (runner.py)
class Result(NamedTuple): returncode: int | None; stdout: str; stderr: str   # None = still running at the deadline
class Runner(Protocol):
    def run(self, args: Sequence[str], *, timeout: float, env: Mapping[str, str] | None = None,
            cwd: Path | None = None, stdin: str | None = None, detach_on_timeout: bool = False) -> Result: ...
```

`background=False` starts neither the clone nor the ticker (tests). `/ready` is 200 when no required setting is
missing and the line clone exists.

## Data

Freeze comment (body, ≤ 65536 characters; an issue whose comment would be longer declines with `issue text too long to freeze`):

```
Castline froze this issue's text at triage. Workers build from this text only; later edits hold the item.
<!-- castline-freeze {"v":1,"repo":"owner/name","issue":12,"title_b64":"…","body_b64":"…","sha256":"<64 hex>","frozen_at":"<RFC 3339>","sig":"<hex>"} -->
```

`sig = hex(HMAC-SHA256(K_frz, canonical JSON of the object without "sig", sorted keys, no spaces))`. The held marker is
the same form with `castline-held {"v":1,"repo","issue","live_sha256","at","sig"}` and the visible line
`Castline held this item: the issue was edited after triage.`

Worker report file `<state>/workers/<worker_id>.json`: the request body plus `received_at`. File names use the
`worker_id` with every character outside `[A-Za-z0-9._-]` replaced by `_`.
