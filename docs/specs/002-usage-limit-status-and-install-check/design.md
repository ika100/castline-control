# Design — 002 Usage limit, status and install check follow the Claude auth mode

## Decisions

- **Control stays a thin adapter; every pace, stop, estimate and limit is the dispatcher's** (non-goals, AC-002.3).
  Control reads them only from `cplat dispatch status --json` (`plan`, `cost`, `tokens`, `held[]`, `starts`) and passes
  the claim command's `reason` unchanged. No timer, reading or limit state is added to control.
- **The image pins sdlc-foundry v6.3.0** (`ARG SDLC_FOUNDRY_REF=v6.3.0`, A1): the first release with the fix of
  ika100/sdlc-foundry#1795 (AC-272.11 as amended: an old reading without a calibration opens one unit,
  `plan.new_reading`). castline-worker pins the same ref in its own repo.
- **The auth mode has no default** (AC-002.7). `CASTLINE_CLAUDE_AUTH` is read as text; `Settings.auth_mode` is
  `"subscription"`, `"api-key"` (trimmed, lower-cased) or `None`. `None` puts `CASTLINE_CLAUDE_AUTH` into `missing()`,
  so `/ready` answers 503 and no clone or ticker starts, while `/health`, `/v1/status` and `/v1/check` still answer.
  The required Claude credential follows the mode (`CLAUDE_CODE_OAUTH_TOKEN` or `ANTHROPIC_API_KEY`); with no mode,
  neither is listed, only the mode.
- **`cplat` gets only the credential of the mode.** `call_env` sets `CLAUDE_CODE_OAUTH_TOKEN` and removes any inherited
  `ANTHROPIC_API_KEY` on a subscription, and the reverse on an API key, so the dispatcher's own model calls (premise
  check) on a subscription never fall back to paid API usage (system AC-001.19). With no mode both are removed.
- **`CASTLINE_DAILY_BUDGET_USD` is now read, for the comparison only** (Notes for this repo): a positive finite number,
  else `None`. Control still keeps no budget state; the ledger stays the dispatcher's.
- **Budget policy agreement before every claim** (AC-002.6). ADR: [docs/adr/001-budget-policy-follows-the-auth-mode.md](../../adr/001-budget-policy-follows-the-auth-mode.md).
  A new module `budget_policy.py` compares the auth mode with the policy the dispatcher shows. `POST /v1/slots/claim`
  asks `PolicyGate.check()` after recording the worker's ask and before the claim desk; a disagreement answers 204
  with the contract's reason and runs no claim command. The gate reuses one `cplat dispatch status --json` for at most
  60 s (Timeouts), so a corrected policy on main counts within 2 minutes (60 s clone refresh + 60 s reuse). A status
  read that fails answers as a failing claim command: `503 dispatcher_failed`, nothing handed out.
- **Status becomes schema 2** (AC-002.1, AC-002.2) with `auth_mode`, `start_holds` and `plan_usage`; `budget` is present
  only with `api-key`, `plan_usage` only on a subscription whose status has a `plan` object. `slots[].worker_lost` stays
  (A2). The owner status call computes the policy agreement from the status it has just read (no gate cache).
- **`castline-ctl status` prints the usage line of the mode only**; on a subscription no `$` appears anywhere in the
  text (AC-002.2).
- **Install check rows follow the mode** (AC-002.7): `claude auth mode` first, `claude credential (control)` checks the
  mode's credential, `daily budget setting` appears only with `api-key` and now checks `CASTLINE_DAILY_BUDGET_USD`,
  and the new `budget policy` row uses the same comparison as the claim gate.
- **Reasons pass through unchanged.** The 204 `X-Castline-Reason` of a dispatcher hold (window stop, weekly pace, usage
  limit, first or new reading, paused, budget) is the claim command's `reason` as printed. Control does not rewrite
  or derive it (Contract: "Other reasons pass through unchanged"). v6.3.0 words the hold of an old
  reading `plan usage unknown (waiting for the new reading)` (its `held[]` detail); AC-002.5 (amended 2027-01-02,
  owner-approved) says the other claim answers 204 with the dispatcher's reason exactly as printed and status lists
  that hold text. This design does not map one text onto the other.
- **The tests of AC-002.4 run the real pinned `cplat`.** ADR: [docs/adr/002-tests-run-the-pinned-cplat.md](../../adr/002-tests-run-the-pinned-cplat.md).
  `scripts/pinned_cplat.py` resolves it (the image's `/usr/local/bin/cplat`, else a cached shallow clone of the
  Dockerfile's ref run with the test interpreter); the `pinned_cplat` fixture in `tests/conftest.py` puts it first on
  `PATH`. `pyyaml` and `ruamel.yaml` (the release's own two packages) become dev dependencies. The GitHub side of such
  a test (a `gh` stub, a local `origin`, a `castline-admit` stub on `PATH`) is the acceptance tests' own support.
- **The spec-001 acceptance world runs as an API-key install** (AC-002.8): its fake dispatcher shows `plan: null` and
  `cost.limit_usd: 20.0`, so its tests set `CASTLINE_CLAUDE_AUTH=api-key` and `CASTLINE_DAILY_BUDGET_USD=20`; the
  coders' `castline_settings` fixture does the same.

## Modules

All under `src/castline_control/` unless named otherwise.

| Module | Responsibility | New / changed |
|---|---|---|
| `settings.py` | `castline_claude_auth: str \| None`, `auth_mode`, `castline_daily_budget_usd`, `daily_budget_usd`; `missing()` by mode | changed |
| `cplat.py` | `call_env` passes only the mode's Claude credential | changed |
| `budget_policy.py` | `mismatch()`, `fix()`, `POLICY_REASON`, `PolicyGate` (60 s reuse) | new |
| `api/worker.py` | claim call asks the gate before the claim desk | changed |
| `main.py` | `app.state.policy_gate` | changed |
| `status_view.py` | schema 2: `auth_mode`, `start_holds`, `plan_usage`, mode-dependent `budget` | changed |
| `ctl.py` | status text: auth mode, holds, the mode's usage line | changed |
| `install_check.py` | rows `claude auth mode`, mode credential, `daily budget setting` (api-key), `budget policy` | changed |
| `scripts/pinned_cplat.py` | resolve or fetch the pinned `cplat` for tests | new |
| `tests/conftest.py` | `pinned_cplat` fixture; settings fixture as an API-key install | changed |
| `Dockerfile` | `SDLC_FOUNDRY_REF=v6.3.0` | changed |

## Configuration

| Variable | Required | Meaning |
|---|---|---|
| `CASTLINE_CLAUDE_AUTH` | yes, no default | `subscription` or `api-key`; missing or other: not ready, claims held by the policy reason, check fails |
| `CLAUDE_CODE_OAUTH_TOKEN` | with `subscription` | the dispatcher's model calls; the only Claude credential passed to `cplat` on a subscription |
| `ANTHROPIC_API_KEY` | with `api-key` | the same for an API-key install |
| `CASTLINE_DAILY_BUDGET_USD` | with `api-key` (checked, not for readiness) | the installed daily budget; compared with `budget.usd_per_day` of the line repo |

## Contract

The spec's Contract section is binding; this fixes what it leaves open.

### Budget policy (`budget_policy.py`)

```python
POLICY_REASON = "budget policy does not match the install: run castline check"
MAX_AGE_SECONDS = 60.0

def mismatch(status: Mapping[str, Any], auth_mode: str | None, daily_usd: float | None) -> str | None:
    """None when the line repo's policy agrees with the install, else the problem in one line."""

def fix(auth_mode: str | None, daily_usd: float | None, line_repo: str) -> str:
    """The check's one-line fix for a disagreement (contract texts)."""

class PolicyGate:
    def __init__(self, status: Callable[[], dict[str, Any]], settings: Settings,
                 monotonic: Callable[[], float] = time.monotonic) -> None: ...
    def check(self) -> str | None:
        """POLICY_REASON or None; reuses a status younger than 60 s; raises CplatError when it cannot be read."""
```

`mismatch` (dispatcher fields: `plan`, `cost.limit_usd`, `cost.month_limit_usd`, `tokens.limit`):

| Auth mode | Agrees when | Problem text otherwise (first that applies) |
|---|---|---|
| `None` | never | `the Claude auth mode is not set` |
| `subscription` | `plan` is an object and `cost.limit_usd`, `cost.month_limit_usd`, `tokens.limit` are all null | `the line repo's budget is not mode plan`; `the line repo's budget sets a daily, monthly or token cap` |
| `api-key` | `plan` is null and `cost.limit_usd` equals `daily_usd` (within 0.005) | `the line repo's budget is mode plan`; `CASTLINE_DAILY_BUDGET_USD is not set`; `the line repo's usd_per_day <x> is not the installed <y>` |

`fix` texts (the check truncates to 200 characters):
- `subscription`: `set budget to {mode: plan} without usd_per_day, usd_per_month and tokens_per_day in .platform/dispatch.yml of <line repo>`
- `api-key`: `set budget to {mode: cost, usd_per_day: <installed budget>} in .platform/dispatch.yml of <line repo>, or re-run the install with its value`; `<installed budget>` is `daily_usd` formatted with `:g`, or `<daily budget>` when unset.
- `None`: `set CASTLINE_CLAUDE_AUTH to subscription or api-key first; the budget policy is compared with it`

### `POST /v1/slots/claim`

Order: bearer (401) → body (422) → `slot_labels.asks_for_work` → `PolicyGate.check()`:
- `CplatError` → `503 dispatcher_failed`, message the error line; the claim command is not run.
- `POLICY_REASON` → `204`, `X-Castline-Reason: budget policy does not match the install: run castline check`; the
  claim command is not run; a `policy_mismatch` warning is logged with the problem text.
- `None` → the claim desk exactly as in spec 001 (200 with the claim bytes, or 204 with the dispatcher's `reason`).

### `GET /v1/status` (schema 2)

| Field | Source |
|---|---|
| `schema` | `2` |
| `auth_mode` | `settings.auth_mode` |
| `line_state`, `slots`, `needs`, `credentials` | unchanged from spec 001 (`slots[].worker_lost` kept) |
| `budget` | `api-key` only, as spec 001 (`daily_usd` = `cost.limit_usd` or 0, `used_usd`, `usage_unknown`, `resets_at` next 00:00 UTC, `reached`); else `null` |
| `plan_usage` | `subscription` and status `plan` is an object; else `null`. Mapping below |
| `start_holds` | list below, in this order, without repeating a `reason` |

`plan_usage` from status `plan` (`now` = the request clock):

```
source        = "usage-limit message" if plan.source == "limit" else plan.source   # reading | estimate | unknown
read_at       = utc_z(plan.read_at)
age_minutes   = floor((now - read_at) / 60 s), at least 0; null without read_at
five_hour     = {used_percent: plan.five_hour.used, stop_percent: plan.five_hour.stop, resets_at: utc_z(plan.five_hour.resets_at)}
week          = {used_percent: plan.seven_day.used, pace_percent: plan.seven_day.pace,
                 target_percent: plan.seven_day.target, resets_at: utc_z(plan.seven_day.resets_at)}
```

`start_holds` (each `{reason: str, until: str | null}`):
1. status `paused` non-null → `{"paused", null}`.
2. a `budget` need in `needs` → `{"budget", next 00:00 UTC}`.
3. `plan.hold` non-null → `{plan.hold, until}`; `until` = `plan.limit_until` when set; else
   `plan.five_hour.resets_at` when `five_hour.used >= five_hour.stop`; else `plan.seven_day.resets_at`.
4. `plan.first_reading` true → `{"plan usage unknown (waiting for the first reading)", null}`.
5. each `held[]` entry with `reason: "budget"`: `{detail, null}`, unless that text is already listed, equals
   `plan.hold`, or (with a `budget` need raised) equals `starts.text`.
6. `budget_policy.mismatch(...)` not None → `{POLICY_REASON, null}`.

Empty list: nothing holds hand-offs.

### `castline-ctl status` text

```
line: running
claude auth: subscription                      (or: claude auth: not set (run castline check))
slot 1: idle
slot 2: building owner/repo#12 since …        (unchanged from spec 001, including the lost-worker line)
needs: none | needs: + lines as spec 001
holds: none
  or
holds:
  plan window 83 % >= 80 % (until Fri 15:45 UTC)
  paused
plan usage: 5h 83 % (stop 80 %, resets 15:45 UTC), week 41 % (pace 46 %, target 92 %, resets Mon 00:00 UTC), reading 4 min old
credentials: none | credentials: + lines as spec 001
```

- The usage line: with `api-key` the spec-001 `budget:` line; with `subscription` the `plan usage:` line, or
  `plan usage: not available (the line repo's budget is not mode plan)` when `plan_usage` is null; with no auth mode no
  usage line.
- `plan usage:` parts: a null percent prints `?`; `pace` is left out when `pace_percent` is null; the 5-hour reset
  prints `HH:MM UTC`, the weekly reset `Ddd HH:MM UTC`, a null reset is left out. The age part by source:
  `reading <n> min old`, `estimate from a reading <n> min old`, `usage-limit message` (with ` <n> min old` when the
  age is known), `no reading yet` for `unknown`.
- A hold's `until` prints as `(until Ddd HH:MM UTC)`, one form for every hold, so the text needs no clock; a hold
  without `until` prints none.
- No `$` is printed unless the auth mode is `api-key`.

### `GET /v1/check` rows (order)

| name | present | ok when | fix when failing |
|---|---|---|---|
| `claude auth mode` | always | `auth_mode` not None | `set CASTLINE_CLAUDE_AUTH to subscription or api-key` |
| `github app key` … `secret scanning and push protection` | as spec 001 | unchanged | unchanged |
| `daily budget setting` | `api-key` only | `daily_budget_usd` not None | `set CASTLINE_DAILY_BUDGET_USD to the daily budget in USD (re-run the install with it)` |
| `budget policy` | always | `cplat dispatch status --json` succeeds and `mismatch` is None | `budget_policy.fix(...)`; when the status cannot be read, the `cplat` error's first line |
| `claude credential (control)` | always | subscription: `CLAUDE_CODE_OAUTH_TOKEN` set; api-key: `ANTHROPIC_API_KEY` set | subscription: `set CLAUDE_CODE_OAUTH_TOKEN (from claude setup-token)`; api-key: `set ANTHROPIC_API_KEY`; no mode: `set CASTLINE_CLAUDE_AUTH first, then the credential of that mode` |
| `<worker_id>: <name>`, `worker reports` | as spec 001 | unchanged | unchanged |

`castline-ctl check` output and exit codes are unchanged (`all checks passed`, exit 0; else exit 1).

### Pinned `cplat` for tests (`scripts/pinned_cplat.py`)

```python
@dataclass(frozen=True)
class PinnedCplat:
    ref: str            # the Dockerfile's SDLC_FOUNDRY_REF
    platform: Path      # the sdlc-foundry checkout (CPLAT_PLATFORM)
    bin_dir: Path       # holds an executable `cplat`

def pinned_ref(dockerfile: Path) -> str                  # ARG SDLC_FOUNDRY_REF=<ref>; ValueError when absent
def ensure(repo_root: Path, cache: Path | None = None) -> PinnedCplat
    # 1. CPLAT_PLATFORM set and /usr/local/bin/cplat exists (the image) -> use them
    # 2. else <cache or $XDG_CACHE_HOME or ~/.cache>/castline-control/sdlc-foundry/<ref>: shallow clone of
    #    https://github.com/ika100/sdlc-foundry at <ref> unless present (clone into a temp dir, then rename);
    #    bin/cplat = "#!/bin/sh\nexec <sys.executable> <checkout>/scripts/cplat/cplat.py \"$@\""
    # raises RuntimeError naming the ref and the git error when the fetch fails
```

Fixture (`tests/conftest.py`): `pinned_cplat(monkeypatch, tmp_path) -> PinnedCplat` calls `ensure`, turns a
`RuntimeError` into `pytest.fail` (never a skip), prepends `bin_dir` to `PATH`, sets `CPLAT_PLATFORM`, and points `HOME`
and `XDG_CONFIG_HOME` at `tmp_path` so no developer configuration is read.

## Data

No new stored data. `CASTLINE_STATE_DIR` is unchanged; readings reported by slots are stored by the dispatcher under
`XDG_STATE_HOME` (`<state>/xdg-state`) by `cplat dispatch report-claim`.
