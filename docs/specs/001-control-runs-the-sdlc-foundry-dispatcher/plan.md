---
spec_id: 001-control-runs-the-sdlc-foundry-dispatcher
shape: service-python
spec_hash: e4f10d9d0f61
summary: Control wraps the pinned sdlc-foundry dispatcher for two remote slots - admission with frozen issue text, claim and outcome pass-through, unit tokens, owner API, castline-ctl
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
human_steps:
  - "GitHub App of Castline: permissions Contents RW, Pull requests RW, Issues RW, Actions RW, Checks R, Statuses R, Metadata R, Administration R; no Workflows; install it on the line repo, the run store (CPLAT_RUNS_REPO) and the line repo's system repo"
  - Store the App private key, CASTLINE_WORKER_AUTH (a random 32-byte value) and control's CLAUDE_CODE_OAUTH_TOKEN (claude setup-token) in the secret store entries g1 names
  - Commit .platform/dispatch.yml in the line repo with slots 2 and budget.usd_per_day
  - Apply the triaged label by hand (a writer, not a bot) for issues that should reach the line
---

# Plan — 001 Control runs the sdlc-foundry dispatcher

Design: [design.md](design.md). Every task writes its unit tests under `tests/unit/`; acceptance tests are the testers'
and are not listed. All tasks use the seams of design.md (`Runner`, an injected `httpx.Client`, a `clock`), so no test
reaches GitHub or a real `cplat`.

Departures from the architect's practices:
- Stateless service: the dispatcher's state needs a persistent volume (claim records are files); control adds no state of its own.
- Skeleton file edited: the Dockerfile must bundle the pinned sdlc-foundry release; recorded in `docs/project-notes.md`.

## t1 — Add httpx and PyJWT[crypto] runtime dependencies and the two console scripts

**Files:** pyproject.toml, uv.lock
**Covers:** none (manifests only)
**Goal:** the runtime packages the GitHub client needs, and the entry points the image puts on PATH.

**Implementation notes:**
- `dependencies` gain `httpx>=0.27` and `pyjwt[crypto]>=2.9`.
- `[project.scripts]`: `castline-ctl = "castline_control.ctl:main"`, `castline-admit = "castline_control.admit_cli:main"`.
- Refresh `uv.lock` through devbox (never `uv add` or `pip` directly); `devbox run audit` stays green.

**Done when:** `devbox run ci` passes with the new lock.

## t2 — Settings, error envelope, worker report store and slot labels

**Files:** src/castline_control/settings.py, src/castline_control/errors.py, src/castline_control/worker_reports.py, src/castline_control/slot_labels.py, src/castline_control/api/__init__.py, docs/env-vars.md, tests/unit/test_settings.py, tests/unit/test_errors.py, tests/unit/test_worker_reports.py
**Covers:** AC-001.9, AC-001.11
**Goal:** the shared pieces every router uses.

**Implementation notes:**
- `Settings` (pydantic-settings) with every variable of design.md "Configuration"; required ones are optional at
  construction so `import castline_control.main` never fails; `missing() -> list[str]`; derived paths (`xdg_state`,
  `clones`, `workers`, `outcomes`) under `CASTLINE_STATE_DIR`.
- `ApiError(status: int, code: str, message: str)` and `install_handlers(app)` producing `{"detail": {"code", "message"}}`; 422 stays FastAPI's.
- `WorkerReports(dir)`: `save(worker_id, body, received_at)`, `all() -> list[Report]`; file name sanitizing as design.md Data; atomic write (temp + rename).
- `SlotLabels`: thread-safe `set(claim_id, worker_id)`, `get(claim_id) -> str | None`.
- `api/__init__.py` empty package marker.
- `docs/env-vars.md`: a "Castline" table with every new variable.

**Done when:** unit tests pass; `devbox run quality` green.

## t3 — Subprocess runner, cplat verb wrappers and line repo sync

**Files:** src/castline_control/runner.py, src/castline_control/cplat.py, src/castline_control/repo_sync.py, tests/unit/test_runner.py, tests/unit/test_cplat.py, tests/unit/test_repo_sync.py
**Covers:** AC-001.3, AC-001.4, AC-001.7
**Goal:** one place where control calls `cplat` and git, with the deadlines of the contract.

**Implementation notes:**
- `Runner` protocol and `SubprocessRunner` as design.md `create_app`; `detach_on_timeout=True` leaves the process
  running and reaps it in a background thread (returns `returncode=None`); otherwise kill at the deadline.
- `Cplat(runner, settings, token_provider: Callable[[], str])`; env per call: inherited env plus `GH_TOKEN`,
  `CPLAT_RUNS_REPO`, `XDG_STATE_HOME`, `TZ=UTC`, `GIT_CONFIG_COUNT/KEY/VALUE` setting
  `credential.https://github.com.helper` to `!gh auth git-credential`; never logs env values.
- Wrappers: `claim() -> ClaimResult` (`--lease 180 --admit castline-admit`, 55 s), `report(path) -> ReportResult`
  (110 s, detached on deadline), `status() -> dict` (30 s), `needs() -> dict` (cwd clone, 30 s),
  `pause_drain()`, `resume()`, `answer(item, text)` (120 s, detached), `hold(item, reason)`, `notify_once(system_clone)`.
- A non-zero exit raises `CplatError(first ERROR line, returncode)`; unparsable JSON raises too.
- `RepoSync(runner, settings, token_provider)`: `ensure()` clones `CASTLINE_LINE_REPO` into `<state>/clones/<owner>__<name>`
  (and the system repo named by its `.platform-app.yml` `gitops_apps[0]`, when present); `refresh()` runs
  `git fetch` + `git merge --ff-only origin/<default>`, re-cloning when that fails; `line_clone`, `system_clone` properties.

**Done when:** unit tests cover each wrapper's argv, deadline and exit mapping with a fake runner.

## t4 — GitHub App client (installation and unit tokens, user admin check) and admission keys

**Files:** src/castline_control/github_app.py, src/castline_control/keys.py, tests/unit/test_github_app.py, tests/unit/test_keys.py
**Covers:** AC-001.5, AC-001.9
**Goal:** every GitHub call control makes, and the HMAC keys.

**Implementation notes:**
- `GitHubApp(http: httpx.Client, app_id, pem, clock)`: RS256 JWT (10 min); `installation_id(repo)`;
  `control_token() -> str` scoped to line repo, run store and the line repo's system repo, cached until 10 min before expiry.
- `unit_token(repo) -> UnitToken(token, expires_at, repos, permissions)` with exactly the permission set of the contract;
  refuses (`ValueError`) the run store and `CASTLINE_SYSTEM_REPO`.
- `api(method, path, *, token=None, json=None) -> httpx.Response`: 30 s per call, two retries on connection errors and
  5xx; raises `GitHubUnavailable` after them; paginated `get_all(path)`.
- `user_admin(token, repo) -> AdminCheck(login | None, admin: bool, signed_in: bool)`.
- `keys.py` exactly as design.md (`derive`, `admission_value`, `item_key_of_claim`, `same`).

**Done when:** unit tests with `httpx.MockTransport` check the token request body (repositories, permissions), the refusal
of the run store and system repo, retries, and the admission value vectors.

## t5 — Admission step castline-admit with signed freeze comments and the edited-issue hold

**Files:** src/castline_control/freeze.py, src/castline_control/admission.py, src/castline_control/admit_cli.py, tests/unit/test_freeze.py, tests/unit/test_admission.py, tests/unit/test_admit_cli.py
**Covers:** AC-001.1, AC-001.2
**Goal:** approve only owner-caused items, freeze issue text at triage, hold an edited issue once.

**Implementation notes:**
- `freeze.py` as design.md Data: base64 title/body, canonical JSON signature, 65536-character limit.
- `decide(request, gh, cplat, keys)` exactly the decision list of design.md "castline-admit"; a ship admits only an approved/building spec on the default branch.
- Writer check by the newest `triaged` `labeled` event and the actor's `role_name` in admin/maintain/write.
- App-authored check: `performed_via_github_app.id == CASTLINE_GITHUB_APP_ID`, then signature; others ignored.
- First admission: post the freeze comment, add label `castline-frozen`, return `issue` = frozen text.
- Mismatch or gone: `edited()` raises `cplat dispatch hold issue-<N> --reason "issue edited after triage"` once per live SHA (held marker).
- `sweep(repo, …)`: open issues labelled `castline-frozen`, same check as admission, returns the issues held.
- `admit_cli.main()`: reads stdin, builds settings, GitHub client and `Cplat` from env, prints one JSON object
  (`{"admit": true, "value", "issue"}` or `{"admit": false, "reason"}`), exit 0; `GitHubUnavailable` → decline `github unavailable`.

**Done when:** acceptance tests of AC-001.1 and AC-001.2 that exercise the admission step pass, plus unit tests for a
forged freeze comment, a bot-applied label and a cleared hold that is not raised again.

## t6 — Worker API - claim, outcome, token, checks

**Files:** src/castline_control/worker_auth.py, src/castline_control/api/worker.py, tests/unit/test_worker_api.py
**Covers:** AC-001.3, AC-001.4, AC-001.5
**Goal:** the four worker calls of the contract.

**Implementation notes:**
- `worker_auth.require_worker` dependency: `hmac.compare_digest` against `CASTLINE_WORKER_AUTH` → `401 worker_auth`.
- Claim: `cplat.claim()`, `200` raw bytes / `204` + `X-Castline-Reason` / `503 dispatcher_failed`; record the slot label.
- Outcome: request models per design.md (extra allowed); the 403 sequence (header first, same message every time);
  raw body written to `<state>/outcomes/<claim_id>.<uuid4>.json`; exit mapping incl. `503 dispatcher_busy`.
- Token: the claim must be building in `dispatch status` with an unexpired lease and the header must match; mint
  `unit_token(status.repo)`; `201` body as contract; `503 github_unavailable`.
- Checks: validate (`status` Literal, `fix` ≤ 200, `sdlc_foundry_version` required, `worker_id` ≤ 253), `WorkerReports.save`, `204`.
- Router built by `worker_router(deps) -> APIRouter`, with deps from `request.app.state`.

**Done when:** acceptance tests of AC-001.3, AC-001.5 and the API part of AC-001.4 pass once t11 wires the router
(before that, unit tests on a bare FastAPI app with `install_handlers`).

## t7 — Owner API - sign-in guard, status view, pause, resume, answer

**Files:** src/castline_control/owner_auth.py, src/castline_control/items.py, src/castline_control/status_view.py, src/castline_control/api/owner.py, tests/unit/test_owner_auth.py, tests/unit/test_items.py, tests/unit/test_status_view.py, tests/unit/test_owner_api.py
**Covers:** AC-001.6, AC-001.7, AC-001.9, AC-001.10
**Goal:** the four guarded owner calls.

**Implementation notes:**
- `owner_auth.require_owner` dependency: the four-step check of design.md, 60 s cache keyed by `sha256(token)`; runs before anything else.
- `items.py`: `parse(item_id) -> Item(repo, kind, number | spec)`, `format_*`, `cplat_item(item)` (`#N` / `spec-NNN`), `state_of(item, status, needs) -> str`.
- `status_view.build(status, needs, reports, settings, clock) -> dict` exactly the field table of design.md; UTC `Z` times.
- `line_state(status) -> str` shared by status, pause and resume.
- Routes: `GET /v1/status`, `POST /v1/line/pause` (`pause_drain`), `POST /v1/line/resume`, `POST /v1/items/{item_id:path}/answer`
  (text 1..4000; `404 unknown_item`, `409 not_waiting` with the state text, `200 answered`).
- `owner_router(deps) -> APIRouter`; `require_owner` exported for t8.

**Done when:** acceptance tests of AC-001.6, AC-001.7, AC-001.9 and AC-001.10 pass once t11 wires the router.

## t8 — Install check GET /v1/check

**Files:** src/castline_control/install_check.py, src/castline_control/api/check.py, tests/unit/test_install_check.py
**Covers:** AC-001.11, AC-001.9
**Goal:** every missing install piece in one run, each with a one-line fix.

**Implementation notes:**
- `run_checks(settings, gh, cplat, reports) -> list[Check]` in the order and wording of design.md's table; each check isolated (one failure never stops the others); fixes ≤ 200 characters.
- Worker checks passed through as `<worker_id>: <name>`; `worker reports` fails when none are stored.
- `check_router(deps)`: `GET /v1/check` guarded by `owner_auth.require_owner`; `200 {passed, checks}`.

**Done when:** acceptance tests of AC-001.11 for the API pass once t11 wires the router.

## t9 — Ticker - clone sync, lease expiry pass, freeze sweep, system notifier pass

**Files:** src/castline_control/ticker.py, tests/unit/test_ticker.py
**Covers:** AC-001.2, AC-001.4, AC-001.8
**Goal:** the periodic work that keeps the dispatcher's needs and notifications current without a dispatcher loop.

**Implementation notes:**
- `Ticker(sync, cplat, gh, keys, settings, period)`: daemon thread; `tick()` runs, each step in its own try/except with a structured log line:
  `sync.refresh()`, `cplat.status()`, `admission.sweep(...)`, `cplat.notify_once(sync.system_clone)` when a system clone exists.
- `start()` / `stop()` (event-based, joins within 5 s); `tick()` callable directly in tests.
- Never calls `claim`, `report-claim` or `dispatch start`.

**Done when:** unit tests show the four steps in order, a failing step not stopping the others, and no notify call without a system clone.

## t10 — castline-ctl command (status text and JSON, pause, resume, answer, check)

**Files:** src/castline_control/ctl.py, tests/unit/test_ctl.py
**Covers:** AC-001.6, AC-001.9, AC-001.10, AC-001.11
**Goal:** the in-pod command the `castline` host command calls.

**Implementation notes:**
- argparse subcommands per design.md "castline-ctl"; httpx with a 10 s total timeout; `CASTLINE_CONTROL_URL`, `CASTLINE_GITHUB_TOKEN`.
- Text rendering of status exactly as the design's example; `--json` prints the document as received.
- Exit codes: 0 ok, 1 check not passed, 2 for 401/403/404/409 (prints `detail.message`), 3 unlisted / timeout.
- `main(argv: list[str] | None = None) -> int`, wrapped by `sys.exit` in the entry point.

**Done when:** unit tests with `httpx.MockTransport` cover every exit code and the status text; acceptance tests of the ctl parts pass.

## t11 — Wire create_app, routers, lifespan and readiness; contract fixtures; read-only API smoke test

**Files:** src/castline_control/main.py, tests/conftest.py, tests/test_smoke_api.py
**Covers:** AC-001.3, AC-001.4, AC-001.9
**Goal:** one app that serves every route, starts the clone and the ticker, and passes the contract check.

**Implementation notes:**
- `create_app(...)` as design.md; `app.state` holds settings, runner, GitHub client, `Cplat`, `RepoSync`, reports, slot labels, keys.
- Lifespan with `background=True` and no missing settings: `RepoSync.ensure()` in a thread, then `Ticker.start()`; stop on shutdown.
- `/ready`: 200 `{"status": "ready"}` when nothing is missing and the line clone exists, else 503 `{"status": "not ready", "missing": [...]}`; `/health`, `/ping`, `/metrics` unchanged; `app = create_app()` stays.
- `tests/conftest.py`: `client` builds a configured app with a fake runner and `MockTransport` (so `tests/test_health.py` stays green);
  override `contract_send` (fill `{claim_id}`, `{worker_id}`, `{item_id}`; worker and owner headers; fake `cplat` answers
  for status, needs, claim, report and answer) and `contract_base` (a valid body per endpoint).
- `tests/test_smoke_api.py`: read-only `@pytest.mark.smoke` check that `GET /v1/status` without a token answers 401 `github_signin_missing`.

**Done when:** every acceptance test of the spec passes, `devbox run test` (contract cases included) and `devbox run ci` are green.

## t12 — Control image bundles sdlc-foundry v6.0.0, git, gh, uv and the Claude CLI

**Files:** Dockerfile, docs/project-notes.md
**Covers:** AC-001.3, AC-001.4
**Goal:** the image runs the pinned dispatcher release with everything its verbs need.

**Implementation notes:**
- Runtime stage: install `git`, `gh` (GitHub's apt repo, pinned major), `nodejs` + `@anthropic-ai/claude-code` (pinned version), `uv`.
- `ARG SDLC_FOUNDRY_REF=v6.0.0`; shallow clone into `/opt/sdlc-foundry`; `ENV CPLAT_PLATFORM=/opt/sdlc-foundry`; a `/usr/local/bin/cplat`
  wrapper that runs `scripts/uv-script.sh scripts/cplat/cplat.py "$@"`; run `cplat --version` at build so uv's environment is cached in the image (`UV_CACHE_DIR` under `/opt`, readable by uid 10001).
- `ENV TZ=UTC`, `CASTLINE_STATE_DIR=/var/lib/castline` (directory owned by 10001); keep numeric `USER 10001:10001`, port 8080, the health check and the CMD.
- `castline-ctl` and `castline-admit` come from the venv (`/app/.venv/bin` on PATH).
- `docs/project-notes.md`: the deliberate Dockerfile deviation, why, and that `/platform:update` review branches must keep it; the one-line-repo decision.
- `devbox run image-build` and `image-scan` pass (new accepted findings only in `.trivyignore.yaml` with reason and expiry, if any — then list that file too via re-plan).

**Done when:** the image builds, `docker run … cplat --version` prints the v6.0.0 platform, and `image-scan` is green.

## g1 — Wire control's secrets, env, notify.yaml, state volume, single replica and in-cluster-only Service

**Repo:** ika100/castline-gitops (`order: before-merge`)
**Files:** applications/castline/system.yaml (the system's `system.yaml`; adjust the path to the repo's real one)
**Covers:** AC-001.4, AC-001.8
**Goal:** the castline-control component entry gives the new code what it needs to start. Skip what the system plan's gitops part already landed.

**Implementation notes:**
- env: `CASTLINE_LINE_REPO`, `CPLAT_RUNS_REPO`, `CASTLINE_GITHUB_APP_ID`, `CASTLINE_STATE_DIR=/var/lib/castline`, `XDG_CONFIG_HOME=/etc/castline/config`
  (plus the provided `CASTLINE_SYSTEM_REPO`, `HTTPS_PROXY`, `NO_PROXY`).
- secrets (ExternalSecret entries): `CASTLINE_GITHUB_APP_PRIVATE_KEY`, `CASTLINE_WORKER_AUTH` (the same entry the worker reads), `CLAUDE_CODE_OAUTH_TOKEN`, channel secrets `CPLAT_SLACK_WEBHOOK_<CHANNEL>` when Slack is used.
- a ConfigMap with `sdlc-foundry/notify.yaml` mounted at `/etc/castline/config`.
- a persistent volume (RWO, 5 Gi) at `/var/lib/castline`, `fsGroup: 10001`; `replicas: 1`, strategy `Recreate`.
- Service port 80 → 8080, probes `/health` and `/ready`, no exposure outside the cluster (AC-001.14 of the system plan).
- egress allowlist: `github.com`, `api.github.com`, `codeload.github.com`, `objects.githubusercontent.com`, `api.anthropic.com`, and the notification hosts in use.

**Done when:** the dev instance syncs Healthy with the new image and `castline-ctl check` lists only the pieces a person still has to provide.
