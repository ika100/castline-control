# Project notes

## Dockerfile deviates from the skeleton (deliberate)

The runtime stage bundles the pinned sdlc-foundry release (`ARG SDLC_FOUNDRY_REF=v6.0.0`, cloned to `/opt/sdlc-foundry`, `CPLAT_PLATFORM` set, `/usr/local/bin/cplat` wrapper), plus git, gh, node with the Claude CLI, and uv. Reason: control runs the dispatcher as a service, so the image must carry the pinned release and everything its verbs need (design ADR control-bundles-pinned-sdlc-foundry). `/platform:update` review branches must keep these additions; do not accept a skeleton Dockerfile over them. Still numeric `USER 10001:10001`, port 8080, same HEALTHCHECK and CMD.

## Decisions

- M1 has exactly one line repo (`CASTLINE_LINE_REPO`): the dispatcher keeps slots, ledger and daily budget per repository, and AC-001.7 forbids control keeping budget state.
- State lives on a persistent volume at `CASTLINE_STATE_DIR` (`/var/lib/castline`; claim records are files). Control adds no state of its own. The component's `volumes` entry in the system repo's `system.yaml` must mount it.
