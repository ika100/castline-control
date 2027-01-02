# ADR-002: Tests run the pinned cplat

**Status:** Proposed (2027-01-02)

## Context

Control is a thin adapter: every worker and owner call becomes a `cplat` subprocess of the sdlc-foundry release the
Dockerfile pins (`ARG SDLC_FOUNDRY_REF`). The tests of spec 001 answer those calls with a fake runner, which checks
control's side but not what the pinned dispatcher really does with a document control passes on. Spec 002 (AC-002.4)
requires that readings and usage-limit outcomes are tested against the real `cplat` of the image, because a fake cannot
show that a reading reaches the dispatcher's pace or that a usage-limit unit resumes at its reported head.

## Decision

Tests that depend on dispatcher behaviour run the real cplat of the sdlc-foundry release the Dockerfile pins, fetched at that ref, never a fake

- `scripts/pinned_cplat.py` resolves that `cplat`: inside the image, `/usr/local/bin/cplat` with `CPLAT_PLATFORM`;
  elsewhere a shallow clone of `ika100/sdlc-foundry` at the Dockerfile's `SDLC_FOUNDRY_REF`, kept in the user's cache
  directory and run with the test interpreter (its two packages are dev dependencies).
- The `pinned_cplat` fixture of `tests/conftest.py` puts it first on `PATH`; control's own `SubprocessRunner` then runs
  it unchanged.
- A fetch that fails fails the test; it never skips, because a gate that checked nothing must fail.

## Consequences

- `devbox run test` needs network access to GitHub once per pinned ref, the first time on a machine.
- Raising `SDLC_FOUNDRY_REF` re-runs these tests against the new release in the same pull request, so a changed
  dispatcher output is found before the image ships.
- Fake-runner tests stay for control's own decisions (auth, error mapping, admission), where they are faster and exact.
