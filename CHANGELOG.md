# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions follow [Semantic Versioning](https://semver.org/).

## [0.2.0] - 2027-01-02

### Added

- On a Claude subscription `castline status` shows the plan's usage (5-hour window and week), the reset times and the
  age of the reading, and every reason why no new work is handed out.
- `castline check` compares the Claude auth mode with `budget` in the line repo's `.platform/dispatch.yml`.

### Changed

- **The line repo's policy must fit the Claude auth mode, else nothing is handed out.** A subscription needs
  `budget: {mode: plan}` without a limit in USD or tokens; an API key needs `mode: cost` with the installed daily amount.
  Change `.platform/dispatch.yml` together with this update.
- sdlc-foundry v6.3.0.
- `castline status` says "the cost of some work was not reported" in the budget line instead of "usage unknown".
- `castline status` says so when a unit has lost its worker, and when it is handed out again, instead of "building" for
  up to three hours. `GET /v1/status` has the new field `slots[].worker_lost`.

### Fixed

- An issue edited while the checks of its finished change run: the change is no longer merged without asking the owner.

## [0.1.3] - 2027-01-01

### Fixed

- `castline answer` releases an issue that was edited before its build started: it is built from the text as it was at
  triage, with the answer. Before, the command refused and the issue had to be closed and written again.

## [0.1.2] - 2027-01-01

### Fixed

- Pass the owner's answer to the next worker of a stopped issue; before, the worker asked the same question again.
- Ask the owner before the finished change of an issue edited after triage is merged.
- Clear the hold of an edited issue once the issue is closed.
- Show the item a slot builds (it read "None") and each stopped item once.

## [0.1.1] - 2026-12-31

### Fixed

- Leave out workers that stopped reporting (#14).
- Keep a claim that takes longer than a worker waits and hand it to the next worker; before, its item stayed reserved
  for three hours with nobody building it. Claims now run one at a time.
- Add `ps` to the image: every claim failed while a finished change was landing.

## [0.1.0] - 2026-12-29

The first release.

### Added

- Control runs the sdlc-foundry dispatcher (v6.0.0) as a service: it hands ready work to the workers, books their
  outcomes, and offers status, pause, resume and answer to the owner (#4).
- `castline-ctl`, the owner's command inside the pod, reads the owner's token and the answer text from stdin (#7).

### Fixed

- Accept an API key as the Claude credential, and log why control is not ready (#5).
- Run `cplat` from its own environment on the read-only root file system (#6).
- Run the status and needs commands side by side for the owner's calls (#9).
- Log why a call failed with 503 (#10).
- Start when the GitHub App is not installed on the system repo (#11).
- The install check sees branch protection and secret scanning when the App has Administration: read, and names the
  permission when it is missing (#12).

### Security

- Claude CLI 2.1.311: 2.1.0 had five fixable HIGH vulnerabilities (#12).
