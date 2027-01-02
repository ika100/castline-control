---
spec_id: 002-usage-limit-status-and-install-check
shape: service-python
spec_hash: c4bb0e708388
summary: Auth mode without default, budget policy agreement before each claim, status schema 2 with start holds and plan usage,
  mode-aware install check, image pinned to sdlc-foundry v6.3.0 with tests against its real cplat
tasks:
- id: t1
  title: Add pyyaml and ruamel.yaml as dev dependencies for the pinned cplat in tests
  files: [pyproject.toml, uv.lock]
  covers: []
  parallel_safe: true
  depends_on: []
  done: true
- id: t2
  title: Auth mode without default, daily budget read, readiness and the mode's credential for cplat
  files: [src/castline_control/settings.py, src/castline_control/cplat.py, tests/conftest.py, tests/unit/test_settings.py,
    tests/unit/test_cplat.py, docs/env-vars.md]
  covers: [AC-002.7, AC-002.8]
  parallel_safe: true
  depends_on: []
  done: true
- id: t3
  title: castline-ctl status text with auth mode, holds and the usage line of the mode
  files: [src/castline_control/ctl.py, tests/unit/test_ctl.py]
  covers: [AC-002.1, AC-002.2]
  parallel_safe: true
  depends_on: []
  done: true
- id: t4
  title: Budget policy agreement and the claim gate
  files: [src/castline_control/budget_policy.py, src/castline_control/api/worker.py, src/castline_control/main.py, tests/unit/test_budget_policy.py,
    tests/unit/test_worker_api.py]
  covers: [AC-002.3, AC-002.5, AC-002.6, AC-002.8]
  parallel_safe: true
  depends_on: [t2]
  done: true
- id: t5
  title: Pin sdlc-foundry v6.3.0 and run the pinned cplat in tests
  files: [Dockerfile, scripts/pinned_cplat.py, tests/conftest.py, tests/unit/test_pinned_cplat.py, docs/project-notes.md]
  covers: [AC-002.4, AC-002.5]
  parallel_safe: true
  depends_on: [t1]
  done: true
- id: t6
  title: Status schema 2 with auth mode, start holds, plan usage and the budget of api-key only
  files: [src/castline_control/status_view.py, tests/unit/test_status_view.py, tests/unit/test_owner_api.py]
  covers: [AC-002.1, AC-002.2, AC-002.3, AC-002.4, AC-002.5, AC-002.6]
  parallel_safe: true
  depends_on: [t2, t4]
  done: true
- id: t7
  title: Install check rows that follow the auth mode, with the budget policy row
  files: [src/castline_control/install_check.py, tests/unit/test_install_check.py]
  covers: [AC-002.7]
  parallel_safe: true
  depends_on: [t2, t4]
  done: true
- id: deps
  title: 'Add the missing dependencies: fixture pinned_cplat'
  files: [devbox.json, devbox.lock, pyproject.toml, uv.lock]
  covers: []
  parallel_safe: false
  depends_on: []
  added_by: red-check
  done: true
human_steps: ['Before this image is promoted, make sure castline-gitops'' system.yaml sets CASTLINE_CLAUDE_AUTH (subscription
    or api-key) on castline-control in every environment, and CASTLINE_DAILY_BUDGET_USD on an api-key install; from this release
    there is no default and control stays not ready without it.', 'Right after the image reaches an environment, change budget
    in the line repo''s .platform/dispatch.yml to the install''s mode (spec A3); castline check names the exact keys. Do it
    one environment at a time.', Pin castline-worker to the same sdlc-foundry release (v6.3.0) in its own repo.]
---

# Plan — 002 Usage limit, status and install check follow the Claude auth mode

Design: [design.md](design.md). Levels: t1, t2, t3 → t4, t5 → t6, t7.

## t1 — Add pyyaml and ruamel.yaml as dev dependencies for the pinned cplat in tests

**Files:** pyproject.toml, uv.lock
**Covers:** none (packages only)
**Goal:** the pinned sdlc-foundry `cplat.py` runs with the test interpreter, so its two packages must be installed in
the dev environment before the tests that run it.

**Implementation notes:**
- Add `pyyaml>=6.0` and `ruamel.yaml>=0.18` to `[project.optional-dependencies] dev` (not to runtime: the image has
  its own `/opt/cplat-venv`).
- Edit `pyproject.toml` by hand, then refresh `uv.lock` with `uv lock` inside the devbox environment (`deps-bump`
  only raises packages already listed); never `pip` or `uv add`.

**Done when:** `devbox run test-fast` and `devbox run audit` pass with the new lock.

## t2 — Auth mode without default, daily budget read, readiness and the mode's credential for cplat

**Files:** src/castline_control/settings.py, src/castline_control/cplat.py, tests/conftest.py, tests/unit/test_settings.py, tests/unit/test_cplat.py, docs/env-vars.md
**Covers:** AC-002.7, AC-002.8
**Goal:** the install's auth mode is read with no default, a missing or wrong one makes control not ready while it
keeps answering, the daily budget setting is read for the comparison, and `cplat` only ever sees the mode's credential.

**Implementation notes:**
- `castline_claude_auth: str | None = None`; property `auth_mode -> Literal["subscription", "api-key"] | None`
  (trimmed, lower-cased; anything else `None`).
- `castline_daily_budget_usd: str | None = None`; property `daily_budget_usd -> float | None` (positive and finite,
  else `None`).
- `missing()`: `CASTLINE_CLAUDE_AUTH` when `auth_mode` is None (then no Claude credential is listed);
  `CLAUDE_CODE_OAUTH_TOKEN` for subscription, `ANTHROPIC_API_KEY` for api-key. The daily budget is not a readiness key.
- `cplat.call_env`: set the mode's credential and pop the other from the inherited env; with no mode pop both.
- `tests/conftest.py`: `castline_settings` becomes an API-key install (`castline_claude_auth="api-key"`,
  `castline_daily_budget_usd="20"`, `anthropic_api_key` set) so `/ready` and the contract fixtures keep working
  against `FakeRunner` (cost 20, no plan).
- `docs/env-vars.md`: `CASTLINE_CLAUDE_AUTH` (required, no default), `ANTHROPIC_API_KEY`, `CLAUDE_CODE_OAUTH_TOKEN`
  (required with subscription), `CASTLINE_DAILY_BUDGET_USD` (now read, for the comparison only).
- Unit tests: each mode, missing, `API-KEY ` normalised, `bogus`; the env of both modes never carries the other
  credential.

**Done when:** the unit tests pass, `tests/test_health.py` stays green, and the AC-002.7 acceptance tests on a missing
or wrong auth mode (not ready, check still answers) pass once t7 is in.

## t3 — castline-ctl status text with auth mode, holds and the usage line of the mode

**Files:** src/castline_control/ctl.py, tests/unit/test_ctl.py
**Covers:** AC-002.1, AC-002.2
**Goal:** `castline-ctl status` prints the schema-2 document as text (design "castline-ctl status text"); `--json`
prints the document unchanged, as before.

**Implementation notes:**
- New line `claude auth: <mode>` after `line:`, or `claude auth: not set (run castline check)`.
- `holds: none` or `holds:` with one `  <reason>` line per `start_holds` entry, ` (until Ddd HH:MM UTC)` when `until`.
- Usage line by `auth_mode`: api-key the spec-001 `budget:` line (only when `budget` is an object); subscription the
  `plan usage:` line from `plan_usage`, or `plan usage: not available (the line repo's budget is not mode plan)`;
  no mode no usage line.
- `plan usage:` format exactly as the contract's example; `?` for null percents; pace left out when null; age part by
  source (`reading <n> min old`, `estimate from a reading <n> min old`, `usage-limit message`, `no reading yet`).
- Never print `$` unless `auth_mode == "api-key"`; a null `budget` must not raise.
- Keep the slot, needs and credentials lines of spec 001 (including the lost-worker line).
- Work only from the JSON document; no import of `status_view`.

**Done when:** unit tests cover both modes, no mode, every source, null fields, and the "no `$` on a subscription"
rule; the ctl parts of AC-002.1 and AC-002.2 acceptance tests pass once t6 is in.

## t4 — Budget policy agreement and the claim gate

**Files:** src/castline_control/budget_policy.py, src/castline_control/api/worker.py, src/castline_control/main.py, tests/unit/test_budget_policy.py, tests/unit/test_worker_api.py
**Covers:** AC-002.3, AC-002.5, AC-002.6, AC-002.8
**Goal:** no claim command runs while the line repo's budget policy disagrees with the install; otherwise the claim
call behaves exactly as in spec 001 and passes the dispatcher's hold reasons unchanged.

**Implementation notes:**
- `budget_policy.py` as the design's contract: `POLICY_REASON`, `mismatch()`, `fix()`, `PolicyGate` (60 s reuse via an
  injectable `monotonic`, thread-safe with a lock; the cached status is dropped after 60 s, never extended).
- `main.py`: `app.state.policy_gate = PolicyGate(cplat.status, settings)`; `WorkerDeps` gains `policy_gate`
  (read with `getattr` fallback so existing unit doubles can add it).
- `api/worker.py` claim: after `asks_for_work`, `reason = await run_in_threadpool(d.policy_gate.check)`;
  `CplatError` → `503 dispatcher_failed`; `POLICY_REASON` → 204 with the header, no `claims.claim()`, a
  `policy_mismatch` warning with the problem text; else unchanged.
- Nothing in control reads or keeps pace, window, limit or reading state; the dispatcher's 204 reasons
  (window stop, weekly pace, usage limit, first or new reading) go out as printed.
- Unit tests: each row of the `mismatch` table (subscription with plan null, with each cap; api-key with a plan,
  unset budget, other `usd_per_day`, equal within 0.005); cache reuse under 60 s and a re-read after; a corrected policy
  is seen on the first check after 60 s; status failure → 503 and no claim command.

**Done when:** the unit tests pass, the AC-002.6 acceptance tests (204 with the reason, no claim command, hand-offs
resume within 2 minutes of a corrected policy) and the claim parts of AC-002.3 and AC-002.5 pass, and the spec-001
acceptance tests pass as an API-key install (AC-002.8).

## t5 — Pin sdlc-foundry v6.3.0 and run the pinned cplat in tests

**Files:** Dockerfile, scripts/pinned_cplat.py, tests/conftest.py, tests/unit/test_pinned_cplat.py, docs/project-notes.md
**Covers:** AC-002.4, AC-002.5
**Goal:** the image carries sdlc-foundry v6.3.0 (the fix of ika100/sdlc-foundry#1795), and tests can run that exact
`cplat` instead of a fake (ADR-002).

**Implementation notes:**
- `Dockerfile`: `ARG SDLC_FOUNDRY_REF=v6.3.0`; nothing else changes (the build's `cplat dispatch claim --help` check
  stays).
- `scripts/pinned_cplat.py`: `PinnedCplat`, `pinned_ref(dockerfile)`, `ensure(repo_root, cache=None)` as the design;
  clone with `git clone --depth 1 --branch <ref>` into a temp dir next to the target, then rename (two test processes
  never see a half clone); the wrapper runs `sys.executable`; typed for mypy; no network call at import.
- `tests/conftest.py`: fixture `pinned_cplat` (function scope; the clone itself is cached on disk): `pytest.fail` on
  `RuntimeError`, `PATH` with `bin_dir` first, `CPLAT_PLATFORM`, `HOME` and `XDG_CONFIG_HOME` under `tmp_path`.
- `tests/unit/test_pinned_cplat.py`: `pinned_ref` reads the Dockerfile (and fails without the ARG); `ensure` with a
  local bare repo tagged `v6.3.0` as the clone source (inject the URL through a module constant or parameter) builds
  the wrapper; one test runs the real `cplat dispatch claim --help` through the fixture.
- `docs/project-notes.md`: the Dockerfile note names v6.3.0; the `CASTLINE_DAILY_BUDGET_USD` decision now says control
  reads it to compare with the line repo's policy (ADR-001) and still keeps no budget state; the auth mode has no
  default; tests that need dispatcher behaviour use the `pinned_cplat` fixture (ADR-002).

**Done when:** `devbox run test-fast` passes including the real `cplat --help` run, `devbox run image-build` succeeds,
and the AC-002.4 acceptance tests (readings reach the dispatcher; a `usage-limit` outcome holds hand-offs until
`reset_at` or 60 minutes, costs no attempt, and the next claim carries `resume: true` with the reported
`head_commit`) pass against the pinned `cplat` once t4 and t6 are in.

## t6 — Status schema 2 with auth mode, start holds, plan usage and the budget of api-key only

**Files:** src/castline_control/status_view.py, tests/unit/test_status_view.py, tests/unit/test_owner_api.py
**Covers:** AC-002.1, AC-002.2, AC-002.3, AC-002.4, AC-002.5, AC-002.6
**Goal:** `GET /v1/status` returns the contract's schema-2 document built per request from `dispatch status`,
`needs`, worker reports and settings (design "GET /v1/status").

**Implementation notes:**
- `schema: 2`, `auth_mode` from settings; `budget` only for api-key (spec-001 `_budget` unchanged), else null.
- `_plan_usage(status, now)`: mapping as the design (`limit` → `usage-limit message`, `age_minutes` floored from
  `read_at`, `seven_day` → `week`); null unless subscription and `plan` is an object.
- `_start_holds(status, need_rows, settings, now)`: the six steps in order, no reason twice; `until` of a plan hold:
  `limit_until`, else the 5-hour reset when at its stop, else the weekly reset; budget `until` is the next 00:00 UTC.
- The policy entry uses `budget_policy.mismatch(status, settings.auth_mode, settings.daily_budget_usd)` and
  `POLICY_REASON`.
- Keep `slots[].worker_lost`, needs and credentials exactly as spec 001 (A2).
- `test_owner_api.py`: the schema assertion becomes 2; its settings get an auth mode.
- Unit tests with status doubles shaped like v6.3.0's `status --json` (`plan` with `five_hour`, `seven_day`,
  `hold`, `limit_until`, `first_reading`, `new_reading`; `held[]` with `reason`/`detail`).

**Done when:** the unit tests pass and the status parts of AC-002.1 to AC-002.6 acceptance tests pass, including
"the next status shows the reported reading" of AC-002.4 against the pinned `cplat`.

## t7 — Install check rows that follow the auth mode, with the budget policy row

**Files:** src/castline_control/install_check.py, tests/unit/test_install_check.py
**Covers:** AC-002.7
**Goal:** one check run lists every failing piece of the install with a one-line fix of at most 200 characters, in
the design's row order, and passes on a subscription without a daily budget.

**Implementation notes:**
- First row `claude auth mode`; `daily budget setting` only with api-key, from `settings.daily_budget_usd` (no `cplat`
  call); new row `budget policy`: one `cplat.status()`; ok when `mismatch(...)` is None; fix `budget_policy.fix(...)`,
  or the `cplat` error's first line when the status cannot be read; with no auth mode the fix of `fix(None, …)`.
- `claude credential (control)` checks the mode's credential with the mode's fix; no mode: its own fix.
- Every other row, the worker rows and `worker reports` stay as spec 001; `_fix` keeps truncating to 200.
- Unit tests: subscription without a budget passes; api-key without `CASTLINE_DAILY_BUDGET_USD` fails both the setting
  and the policy row; each mismatch gives the contract's fix text; a missing auth mode fails its row, the credential
  row and the policy row in the same run.

**Done when:** the unit tests pass and the AC-002.7 acceptance tests (every failing check in one run, exit 1; "all
checks passed" and exit 0 on a subscription without a daily budget) pass.

## deps — Add the missing dependencies

The red check found these missing; add each to the dependency files only.

- fixture pinned_cplat (tests: tests/acceptance/test_usage_limit_pinned_cplat.py::test_a_newer_reading_replaces_the_older_one, tests/acceptance/test_usage_limit_pinned_cplat.py::test_a_usage_limit_outcome_holds_every_hand_off_until_its_reset[3600], tests/acceptance/test_usage_limit_pinned_cplat.py::test_a_usage_limit_outcome_holds_every_hand_off_until_its_reset[None], tests/acceptance/test_usage_limit_pinned_cplat.py::test_the_next_claim_after_the_limit_resumes_the_unit_at_the_reported_head, tests/acceptance/test_usage_limit_pinned_cplat.py::test_the_readings_of_an_outcome_reach_the_dispatcher_as_the_newest_reading)
