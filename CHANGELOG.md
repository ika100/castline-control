# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions follow [Semantic Versioning](https://semver.org/).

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
