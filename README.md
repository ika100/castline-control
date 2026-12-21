# castline-control

> [!WARNING]
> **Under construction, not ready for use.** Castline is being built in the open; nothing here works end to end yet.
> There is **no license yet**: the code is visible but not licensed for reuse. A license follows once milestone M1 works.

**The control service of [Castline](https://ika100.github.io/castline-gitops/)**, which runs sdlc-foundry on a server
you own. Control runs the sdlc-foundry dispatcher, and the [castline-worker](https://github.com/ika100/castline-worker)
replicas are its remote slots. Control:

- admits only work an owner approved or triaged, checked in GitHub, and freezes the issue text at triage;
- hands each unit to a slot and takes back its outcome, cost and run record;
- mints one short-lived GitHub App token per unit, for that unit's repos only;
- keeps the daily budget and the sdlc-foundry notifications;
- offers the owner `status`, `pause`, `resume`, `check` and `answer` through the `castline` host command, for admins
  of the system repo only, and never outside the cluster.

- **Website:** https://ika100.github.io/castline-gitops/ ([vision](https://ika100.github.io/castline-gitops/vision/),
  [repositories](https://ika100.github.io/castline-gitops/repositories/))
- **System repo:** [ika100/castline-gitops](https://github.com/ika100/castline-gitops) holds the specs, the plan, every
  Kubernetes manifest and the installer. This repo only builds and publishes the container image
  `ghcr.io/ika100/castline-control`.
- **What this repo builds for M1:** the `castline-control` section of
  [plan 001](https://github.com/ika100/castline-gitops/blob/main/docs/plan/001-m1-one-owner-s-server.md#castline-control--control-runs-the-sdlc-foundry-dispatcher-for-two-remote-slots-gates-admission-carries-claims-and-outcomes-mints-unit-tokens-owner-api),
  against [spec 001](https://github.com/ika100/castline-gitops/blob/main/docs/specs/001-m1-one-owner-s-server/spec.md).
- **Status:** not built yet. The build starts once sdlc-foundry releases the dispatcher pieces Castline relies on; until
  then this is the sdlc-foundry service template.

Owned by @ika100.

## Quick start

```bash
devbox shell                  # enter the dev environment
devbox run quality            # ruff + mypy
devbox run test               # pytest with coverage
devbox run -- uv run uvicorn castline_control.main:app --reload --port 8080
```

Then `curl http://localhost:8080/ping`.

## Conventions

- Config from environment variables only
- `/health` (liveness) and `/ready` (readiness) on every HTTP service
- Structured JSON logging
- `devbox run <script>` is the only sanctioned entry point for tooling

See `CLAUDE.md` for the full agent workflow and `devbox.json` for the canonical recipes.

## Deploy

| Target | Command |
|---|---|
| Staging / prod | Open a PR in the platform gitops repo or `/instance:promote castline-control --to <env>` |

Image: `ghcr.io/ika100/castline-control` — built and tagged automatically by CI.
