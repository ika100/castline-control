# Architecture decision records

| ADR | Decision |
|---|---|
| [001](001-budget-policy-follows-the-auth-mode.md) | The install's Claude auth mode decides the budget policy; control compares the line repo's dispatch.yml budget with it before every claim, hands out nothing while they disagree, and never writes the policy file |
| [002](002-tests-run-the-pinned-cplat.md) | Tests that depend on dispatcher behaviour run the real cplat of the sdlc-foundry release the Dockerfile pins, fetched at that ref, never a fake |
