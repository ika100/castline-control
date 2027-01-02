# Environment variables

Configuration is read exclusively from environment variables. Defaults below are the application defaults. The deployed values are set per environment in the system's system repo (`system.yaml`: a component's `env`, and `replicas`, `resources` under `instances.<env>`).

## Core

| Variable | Default | Description |
|---|---|---|
| `PORT` | `8080` | HTTP port the service listens on. |
| `LOG_LEVEL` | `INFO` | Logging level. One of `DEBUG`, `INFO`, `WARNING`, `ERROR`. |

## Observability

| Variable | Default | Description |
|---|---|---|
| `OTEL_EXPORTER_OTLP_ENDPOINT` | _(unset — tracing disabled)_ | Standard OpenTelemetry endpoint, e.g. `http://otel-collector:4318`; injected by the platform's observability setting of the environment. When set, `configure_tracing()` runs at startup. |
| `OTEL_EXPORTER_OTLP_PROTOCOL` | `http/protobuf` | `http/protobuf` or `grpc`. |
| `OTEL_SERVICE_NAME`, `OTEL_RESOURCE_ATTRIBUTES` | _(project name)_ | Resource attributes; set by the observability setting of the environment. |
| `OTLP_ENDPOINT` | _(unset)_ | Legacy gRPC endpoint (kept for compatibility); prefer the standard variables. |
| `METRICS_PORT` | `8080` | Port serving `/metrics` (same as the main HTTP port unless overridden). |

## Castline

| Variable | Default | Description |
|---|---|---|
| `CASTLINE_REPOS` | _(required)_ | Comma-separated `owner/name` line repos. M1 serves the first and logs a warning for the rest. |
| `CASTLINE_CLAUDE_AUTH` | _(required, no default)_ | Claude auth mode of the install: `subscription` or `api-key` (trimmed, case-insensitive). Unset or anything else: control starts, answers, but is not ready and `castline-ctl check` names it. |
| `CASTLINE_DAILY_BUDGET_USD` | _(unset)_ | Daily budget of an api-key install, set by the system. Control reads it only to compare it with the line repo's policy; it keeps no budget state (AC-001.7) and it is not a readiness key. |
| `CASTLINE_NOTIFY` | _(unset)_ | `github` or `slack`. At startup control writes `sdlc-foundry/notify.yaml` under `XDG_CONFIG_HOME` from it (GitHub notification issues; `slack` adds Slack). Unset: no file. |
| `SLACK_WEBHOOK_URL` | _(unset)_ | Only with `CASTLINE_NOTIFY=slack`; passed to `cplat` as `CPLAT_SLACK_WEBHOOK_CASTLINE`, never written to the file. |
| `CASTLINE_SYSTEM_REPO` | _(required)_ | System repo whose admins are the owners. Control's own token covers it only where the GitHub App is installed on it; a line repo whose `.platform-app.yml` names a system repo needs that. |
| `CPLAT_RUNS_REPO` | _(required)_ | Private run store repo. |
| `CASTLINE_GITHUB_APP_ID` | _(required)_ | GitHub App id. |
| `CASTLINE_GITHUB_APP_PRIVATE_KEY` | _(required)_ | GitHub App private key (PEM). |
| `CASTLINE_WORKER_AUTH` | _(required)_ | Shared bearer token for workers. |
| `CLAUDE_CODE_OAUTH_TOKEN` | _(required with `subscription`)_ | Claude Code token, passed to `cplat` in that mode only. |
| `ANTHROPIC_API_KEY` | _(required with `api-key`)_ | Anthropic API key, passed to `cplat` in that mode only. |
| `CASTLINE_CLAUDE_EXPIRES_AT` | _(unset)_ | Expiry of the Claude token, RFC 3339. |
| `CASTLINE_STATE_DIR` | `/var/lib/castline` | Writable emptyDir root with `xdg-state/`, `clones/`, `workers/`, `outcomes/`; rebuilt from GitHub and the run store after a restart. |
| `CASTLINE_TICK_SECONDS` | `60` | Seconds between dispatcher ticks. |
| `XDG_CONFIG_HOME` | _(unset)_ | Config home passed to `cplat`; writable emptyDir `/etc/castline/config` in the system. |
| `CPLAT_SLACK_WEBHOOK_<CHANNEL>` | _(unset)_ | Slack webhook per channel, passed through to `cplat`. |
| `CPLAT_SMTP_PASSWORD` | _(unset)_ | SMTP password, passed through to `cplat`. |

Missing required variables make `/ready` answer 503 `{"status":"not ready","missing":[...]}`.
