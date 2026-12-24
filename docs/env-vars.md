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
| `CASTLINE_LINE_REPO` | _(required)_ | `owner/name` of the line repo. |
| `CASTLINE_SYSTEM_REPO` | _(required)_ | System repo whose admins are the owners. |
| `CPLAT_RUNS_REPO` | _(required)_ | Private run store repo. |
| `CASTLINE_GITHUB_APP_ID` | _(required)_ | GitHub App id. |
| `CASTLINE_GITHUB_APP_PRIVATE_KEY` | _(required)_ | GitHub App private key (PEM). |
| `CASTLINE_WORKER_AUTH` | _(required)_ | Shared bearer token for workers. |
| `CLAUDE_CODE_OAUTH_TOKEN` | _(required)_ | Claude Code token, passed to `cplat`. |
| `CASTLINE_CLAUDE_EXPIRES_AT` | _(unset)_ | Expiry of the Claude token, RFC 3339. |
| `CASTLINE_STATE_DIR` | `/var/lib/castline` | Volume root with `xdg-state/`, `clones/`, `workers/`, `outcomes/`. |
| `CASTLINE_TICK_SECONDS` | `60` | Seconds between dispatcher ticks. |
| `XDG_CONFIG_HOME` | _(unset)_ | Config home passed to `cplat`. |
| `CPLAT_SLACK_WEBHOOK_<CHANNEL>` | _(unset)_ | Slack webhook per channel, passed through to `cplat`. |
| `CPLAT_SMTP_PASSWORD` | _(unset)_ | SMTP password, passed through to `cplat`. |

Missing required variables make `/ready` answer 503 `{"status":"not ready","missing":[...]}`.
