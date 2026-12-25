---
spec_id: 001-control-runs-the-sdlc-foundry-dispatcher
shape: service-python
spec_hash: 4f8c6471de04
summary: Control wraps the pinned sdlc-foundry dispatcher for two remote slots - admission with frozen issue text, claim and outcome pass-through, unit tokens, owner API, castline-ctl; re-plan after AC-001.8 was narrowed to the notify.yaml control writes
tasks:
  - id: t1
    title: Add httpx and PyJWT[crypto] runtime dependencies and the two console scripts
    files: [pyproject.toml, uv.lock]
    covers: []
    parallel_safe: true
    depends_on: []
    done: true
  - id: t2
    title: Settings, error envelope, worker report store and slot labels
    files: [src/castline_control/settings.py, src/castline_control/errors.py, src/castline_control/worker_reports.py, src/castline_control/slot_labels.py, src/castline_control/api/__init__.py, docs/env-vars.md, tests/unit/test_settings.py, tests/unit/test_errors.py, tests/unit/test_worker_reports.py]
    covers: [AC-001.9, AC-001.11]
    parallel_safe: true
    depends_on: []
    done: true
  - id: t3
    title: Subprocess runner, cplat verb wrappers and line repo sync
    files: [src/castline_control/runner.py, src/castline_control/cplat.py, src/castline_control/repo_sync.py, tests/unit/test_runner.py, tests/unit/test_cplat.py, tests/unit/test_repo_sync.py]
    covers: [AC-001.3, AC-001.4, AC-001.7]
    parallel_safe: true
    depends_on: [t2]
    done: true
  - id: t4
    title: GitHub App client (installation and unit tokens, user admin check) and admission keys
    files: [src/castline_control/github_app.py, src/castline_control/keys.py, tests/unit/test_github_app.py, tests/unit/test_keys.py]
    covers: [AC-001.5, AC-001.9]
    parallel_safe: true
    depends_on: [t1, t2]
    done: true
  - id: t5
    title: Admission step castline-admit with signed freeze comments and the edited-issue hold
    files: [src/castline_control/freeze.py, src/castline_control/admission.py, src/castline_control/admit_cli.py, tests/unit/test_freeze.py, tests/unit/test_admission.py, tests/unit/test_admit_cli.py]
    covers: [AC-001.1, AC-001.2]
    parallel_safe: true
    depends_on: [t3, t4]
    done: true
  - id: t6
    title: Worker API - claim, outcome, token, checks
    files: [src/castline_control/worker_auth.py, src/castline_control/api/worker.py, tests/unit/test_worker_api.py]
    covers: [AC-001.3, AC-001.4, AC-001.5]
    parallel_safe: true
    depends_on: [t2, t3, t4]
    done: true
  - id: t7
    title: Owner API - sign-in guard, status view, pause, resume, answer
    files: [src/castline_control/owner_auth.py, src/castline_control/items.py, src/castline_control/status_view.py, src/castline_control/api/owner.py, tests/unit/test_owner_auth.py, tests/unit/test_items.py, tests/unit/test_status_view.py, tests/unit/test_owner_api.py]
    covers: [AC-001.6, AC-001.7, AC-001.9, AC-001.10]
    parallel_safe: true
    depends_on: [t2, t3, t4]
    done: true
  - id: t8
    title: Install check GET /v1/check
    files: [src/castline_control/install_check.py, src/castline_control/api/check.py, tests/unit/test_install_check.py]
    covers: [AC-001.11, AC-001.9]
    parallel_safe: true
    depends_on: [t2, t3, t4, t7]
    done: true
  - id: t9
    title: Ticker - clone sync, lease expiry pass, freeze sweep, system notifier pass
    files: [src/castline_control/ticker.py, tests/unit/test_ticker.py]
    covers: [AC-001.2, AC-001.4, AC-001.8]
    parallel_safe: true
    depends_on: [t3, t5]
    done: true
  - id: t10
    title: castline-ctl command (status text and JSON, pause, resume, answer, check)
    files: [src/castline_control/ctl.py, tests/unit/test_ctl.py]
    covers: [AC-001.6, AC-001.9, AC-001.10, AC-001.11]
    parallel_safe: true
    depends_on: [t1]
    done: true
  - id: t11
    title: Wire create_app, routers, lifespan and readiness; contract fixtures; read-only API smoke test
    files: [src/castline_control/main.py, tests/conftest.py, tests/test_smoke_api.py]
    covers: [AC-001.3, AC-001.4, AC-001.9]
    parallel_safe: false
    depends_on: [t5, t6, t7, t8, t9]
    done: true
  - id: t12
    title: Control image bundles sdlc-foundry v6.0.0, git, gh, uv and the Claude CLI
    files: [Dockerfile, docs/project-notes.md]
    covers: [AC-001.3, AC-001.4]
    parallel_safe: true
    depends_on: []
    done: true
  - id: g1
    title: Wire control's secrets, env, notify.yaml, state volume, single replica and in-cluster-only Service
    repo: ika100/castline-gitops
    order: before-merge
    files: [applications/castline/system.yaml]
    apps: [castline-control-dev]
    covers: [AC-001.4, AC-001.8]
    parallel_safe: true
    depends_on: []
    done: true
  - id: t13
    title: Pin the AC-001.8 notify.yaml control writes at startup (github and slack alike)
    files: [src/castline_control/notify_config.py, tests/unit/test_notify_config.py]
    covers: [AC-001.8]
    parallel_safe: true
    depends_on: []
    done: true
human_steps:
  - "GitHub App of Castline: permissions Contents RW, Pull requests RW, Issues RW, Actions RW, Checks R, Statuses R, Metadata R, Administration R; no Workflows; install it on the line repo, the run store (CPLAT_RUNS_REPO) and the line repo's system repo"
  - Store the App private key, CASTLINE_WORKER_AUTH (a random 32-byte value) and control's CLAUDE_CODE_OAUTH_TOKEN (claude setup-token) in the secret store entries g1 names
  - Commit .platform/dispatch.yml in the line repo with slots 2 and budget.usd_per_day
  - Apply the triaged label by hand (a writer, not a bot) for issues that should reach the line
---

# Plan — 001 Control runs the sdlc-foundry dispatcher (re-plan after the AC-001.8 amendment)

Design: [design.md](design.md). Previous plan: [plan.v1.md](plan.v1.md).

The owner narrowed AC-001.8 to what control itself does: write sdlc-foundry's `notify.yaml` at startup. Tasks t1 to
t12 and g1 are built and merged; their sections below are short and point at plan.v1.md, which keeps their full
implementation notes. Later fixes on this branch (`CASTLINE_REPOS`, emptyDir state, the notify.yaml written by control
instead of a gitops ConfigMap) are in design.md and `docs/project-notes.md`. The only open work is t13.

The acceptance tests of AC-001.8 in `tests/acceptance/test_owner_calls.py` are the testers': in this build they replace
the `_NotifyingDispatcher` / `_ticker` tests (which tested sdlc-foundry's delivery through a fake) with tests on the
notify.yaml control writes. Coders do not edit that file.

Departures from the architect's practices:
- `done: true` is written by hand on t1 to t12 and g1: the orchestrator asked for it, because every one of them is
  built and merged and a re-run must skip them, which is the opposite of the risk the rule guards against. plan.v1.md
  records no commit ids, so none are copied.
- Skeleton file edited: the Dockerfile must bundle the pinned sdlc-foundry release; recorded in `docs/project-notes.md`.

## t1 — Add httpx and PyJWT[crypto] runtime dependencies and the two console scripts

**Files:** pyproject.toml, uv.lock
**Covers:** none (manifests only)
**Goal:** the runtime packages the GitHub client needs, and the `castline-ctl` and `castline-admit` entry points. Built; notes in plan.v1.md.

**Done when:** done.

## t2 — Settings, error envelope, worker report store and slot labels

**Files:** src/castline_control/settings.py, src/castline_control/errors.py, src/castline_control/worker_reports.py, src/castline_control/slot_labels.py, src/castline_control/api/__init__.py, docs/env-vars.md, tests/unit/test_settings.py, tests/unit/test_errors.py, tests/unit/test_worker_reports.py
**Covers:** AC-001.9, AC-001.11
**Goal:** the shared pieces every router uses. Built; notes in plan.v1.md.

**Done when:** done.

## t3 — Subprocess runner, cplat verb wrappers and line repo sync

**Files:** src/castline_control/runner.py, src/castline_control/cplat.py, src/castline_control/repo_sync.py, tests/unit/test_runner.py, tests/unit/test_cplat.py, tests/unit/test_repo_sync.py
**Covers:** AC-001.3, AC-001.4, AC-001.7
**Goal:** one place where control calls `cplat` and git, with the deadlines of the contract. Built; notes in plan.v1.md.

**Done when:** done.

## t4 — GitHub App client (installation and unit tokens, user admin check) and admission keys

**Files:** src/castline_control/github_app.py, src/castline_control/keys.py, tests/unit/test_github_app.py, tests/unit/test_keys.py
**Covers:** AC-001.5, AC-001.9
**Goal:** every GitHub call control makes, and the HMAC keys. Built; notes in plan.v1.md.

**Done when:** done.

## t5 — Admission step castline-admit with signed freeze comments and the edited-issue hold

**Files:** src/castline_control/freeze.py, src/castline_control/admission.py, src/castline_control/admit_cli.py, tests/unit/test_freeze.py, tests/unit/test_admission.py, tests/unit/test_admit_cli.py
**Covers:** AC-001.1, AC-001.2
**Goal:** approve only owner-caused items, freeze issue text at triage, hold an edited issue once. Built; notes in plan.v1.md.

**Done when:** done.

## t6 — Worker API - claim, outcome, token, checks

**Files:** src/castline_control/worker_auth.py, src/castline_control/api/worker.py, tests/unit/test_worker_api.py
**Covers:** AC-001.3, AC-001.4, AC-001.5
**Goal:** the four worker calls of the contract. Built; notes in plan.v1.md.

**Done when:** done.

## t7 — Owner API - sign-in guard, status view, pause, resume, answer

**Files:** src/castline_control/owner_auth.py, src/castline_control/items.py, src/castline_control/status_view.py, src/castline_control/api/owner.py, tests/unit/test_owner_auth.py, tests/unit/test_items.py, tests/unit/test_status_view.py, tests/unit/test_owner_api.py
**Covers:** AC-001.6, AC-001.7, AC-001.9, AC-001.10
**Goal:** the four guarded owner calls. Built; notes in plan.v1.md.

**Done when:** done.

## t8 — Install check GET /v1/check

**Files:** src/castline_control/install_check.py, src/castline_control/api/check.py, tests/unit/test_install_check.py
**Covers:** AC-001.11, AC-001.9
**Goal:** every missing install piece in one run, each with a one-line fix. Built; notes in plan.v1.md.

**Done when:** done.

## t9 — Ticker - clone sync, lease expiry pass, freeze sweep, system notifier pass

**Files:** src/castline_control/ticker.py, tests/unit/test_ticker.py
**Covers:** AC-001.2, AC-001.4, AC-001.8
**Goal:** the periodic work that keeps the dispatcher's needs current; its `cplat notify --once` pass is the hand-off to
sdlc-foundry's delivery that AC-001.8 now leaves untested here. Built; notes in plan.v1.md.

**Done when:** done.

## t10 — castline-ctl command (status text and JSON, pause, resume, answer, check)

**Files:** src/castline_control/ctl.py, tests/unit/test_ctl.py
**Covers:** AC-001.6, AC-001.9, AC-001.10, AC-001.11
**Goal:** the in-pod command the `castline` host command calls. Built; notes in plan.v1.md.

**Done when:** done.

## t11 — Wire create_app, routers, lifespan and readiness; contract fixtures; read-only API smoke test

**Files:** src/castline_control/main.py, tests/conftest.py, tests/test_smoke_api.py
**Covers:** AC-001.3, AC-001.4, AC-001.9
**Goal:** one app that serves every route, writes notify.yaml, starts the clone and the ticker, and passes the contract check. Built; notes in plan.v1.md.

**Done when:** done.

## t12 — Control image bundles sdlc-foundry v6.0.0, git, gh, uv and the Claude CLI

**Files:** Dockerfile, docs/project-notes.md
**Covers:** AC-001.3, AC-001.4
**Goal:** the image runs the pinned dispatcher release with everything its verbs need. Built; notes in plan.v1.md.

**Done when:** done.

## g1 — Wire control's secrets, env, notify.yaml, state volume, single replica and in-cluster-only Service

**Repo:** ika100/castline-gitops (`order: before-merge`)
**Files:** applications/castline/system.yaml
**Covers:** AC-001.4, AC-001.8
**Goal:** the castline-control component entry gives the code what it needs to start (`CASTLINE_NOTIFY`,
`XDG_CONFIG_HOME` on a writable emptyDir, `SLACK_WEBHOOK_URL` when Slack is used). Merged; notes in plan.v1.md.

**Done when:** done.

## t13 — Pin the AC-001.8 notify.yaml control writes at startup (github and slack alike)

**Files:** src/castline_control/notify_config.py, tests/unit/test_notify_config.py
**Covers:** AC-001.8
**Goal:** the new AC-001.8 acceptance tests pass: for `CASTLINE_NOTIFY=github` and `slack`, the file control writes at
startup enables `stuck`, `hold` and `budget` on that channel, enables nothing that makes the owner's pause, a unit's
start or a merge notify, and holds only sdlc-foundry's own event kinds. The current `notify_config.py` is expected to
satisfy this already; the task is to confirm it against the pinned release and close any gap, not to rewrite it.

**Implementation notes:**
- Check `ALL_EVENTS` against the event kinds of sdlc-foundry v6.0.0's notify configuration (its plugin docs or
  `cplat notify` reference in `/opt/sdlc-foundry` of the image, or the v6.0.0 tag; read its documentation, never import
  its modules). Every kind the `recommended` preset would enable must be listed explicitly, so the preset cannot switch
  on a kind control left out; add a missing kind with every cell `"off"`, and drop any key that is not a v6.0.0 kind.
- Keep `stuck`, `hold` and `budget` in `INSTANT_EVENTS`. Keep `run-done` and `done-on-its-own` (a finished or merged
  unit), `promote` and `triage` off on every channel; there is no pause or start kind, and none may be added.
- Expose the set the tests reason about as one module constant, `NEVER_ON = ("run-done", "done-on-its-own")`, next to
  `INSTANT_EVENTS`, and assert at import (or in the unit test) that the two are disjoint.
- Unit tests in `tests/unit/test_notify_config.py`, parametrised over `github` and `slack`: `stuck`, `hold`, `budget`
  are `instant` on the configured channel (github cell for `github`; github and slack cells for `slack`); no key
  containing `pause`, `start` or `merge` and no key in `NEVER_ON` is `instant` on any channel; `set(events) <= ALL_EVENTS`.
- Startup path unchanged: `create_app(..., background=True)` calls `write_notify_config(settings)` before the lifespan,
  so the acceptance tests may observe the file through `create_app` with a fake runner and `httpx.MockTransport`
  (without entering the lifespan) or through `write_notify_config` directly. Do not move the call; `main.py` is not
  part of this task.
- Never write `SLACK_WEBHOOK_URL` into the file (existing test stays).

**Done when:** the AC-001.8 acceptance tests in `tests/acceptance/test_owner_calls.py` pass, the unit tests above pass,
and `devbox run ci` is green.
