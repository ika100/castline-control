# Project notes

## Dockerfile deviates from the skeleton (deliberate)

The runtime stage bundles the pinned sdlc-foundry release (`ARG SDLC_FOUNDRY_REF=v6.0.0`, cloned to `/opt/sdlc-foundry`, `CPLAT_PLATFORM` set, `/usr/local/bin/cplat` wrapper), plus git, gh, node with the Claude CLI, and uv. Reason: control runs the dispatcher as a service, so the image must carry the pinned release and everything its verbs need (design ADR control-bundles-pinned-sdlc-foundry). `/platform:update` review branches must keep these additions; do not accept a skeleton Dockerfile over them. Still numeric `USER 10001:10001`, port 8080, same HEALTHCHECK and CMD.

## Decisions

- The system wires `CASTLINE_REPOS` (comma-separated line repos), not `CASTLINE_LINE_REPO`. M1 serves the first repo and logs a warning for the rest: the dispatcher keeps slots, ledger and daily budget per repository, and AC-001.7 forbids control keeping budget state.
- No persistent volume. Writable emptyDir volumes sit at `/var/lib/castline` (`CASTLINE_STATE_DIR`) and `/etc/castline/config` (`XDG_CONFIG_HOME`). Control keeps no state of its own and rebuilds after a restart from GitHub and the run store (AC-001.5).
- At startup control writes `sdlc-foundry/notify.yaml` under `XDG_CONFIG_HOME` from `CASTLINE_NOTIFY` (`github` or `slack`). `SLACK_WEBHOOK_URL` (slack only) is never written to the file; it reaches `cplat` as `CPLAT_SLACK_WEBHOOK_CASTLINE` (channel `#castline`).
- The system also sets `CASTLINE_DAILY_BUDGET_USD`, `HTTPS_PROXY` and `NO_PROXY`; control does not read the budget (AC-001.7: no budget state).
