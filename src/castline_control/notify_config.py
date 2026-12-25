"""Write sdlc-foundry's `notify.yaml` at startup from `CASTLINE_NOTIFY`.

The file lives at `$XDG_CONFIG_HOME/sdlc-foundry/notify.yaml` and never holds a secret: the Slack
webhook reaches `cplat` through `CPLAT_SLACK_WEBHOOK_<CHANNEL>` (see `cplat.call_env`).
"""

from __future__ import annotations

from pathlib import Path

import structlog

from .settings import Settings

log = structlog.get_logger()

SLACK_CHANNEL = "#castline"
SLACK_WEBHOOK_ENV = "CPLAT_SLACK_WEBHOOK_CASTLINE"  # name sdlc-foundry derives from SLACK_CHANNEL
# Events a person has to act on or know about at once (sdlc-foundry's GitHub-instant set);
# a pod has no desktop, so every desktop cell is off.
INSTANT_EVENTS = (
    "approve",
    "answer",
    "escalation",
    "alert",
    "smoke",
    "review",
    "signal",
    "stuck",
    "hold",
    "budget",
)
# A finished or merged unit never notifies, on any channel (AC-001.8). sdlc-foundry has no
# pause or start kind, so none is listed and none may be added.
NEVER_ON = ("run-done", "done-on-its-own")
ALL_EVENTS = (
    "approve",
    "answer",
    "escalation",
    "promote",
    "alert",
    "smoke",
    "run-done",
    "retro",
    "review",
    "signal",
    "done-on-its-own",
    "triage",
    "budget",
    "stuck",
    "hold",
)

if set(INSTANT_EVENTS) & set(NEVER_ON):
    raise RuntimeError("INSTANT_EVENTS and NEVER_ON overlap")


def notify_yaml(mode: str) -> str:
    """The file body for `github` (issues only) or `slack` (issues and Slack)."""
    lines = ["preset: recommended", "events:"]
    for event in ALL_EVENTS:
        instant = event in INSTANT_EVENTS
        github = "instant" if instant else '"off"'  # quoted: YAML 1.1 reads bare off as false
        slack = "instant" if instant and mode == "slack" else '"off"'
        cells = [f"github: {github}", f"slack: {slack}", 'desktop: "off"']
        lines.append(f"  {event}: {{{', '.join(cells)}}}")
    if mode == "slack":
        lines.append(f'slack: {{channels: ["{SLACK_CHANNEL}"]}}')
    return "\n".join(lines) + "\n"


def write_notify_config(settings: Settings) -> Path | None:
    """Write `notify.yaml` when `CASTLINE_NOTIFY` is set and `XDG_CONFIG_HOME` known.

    Returns the path written, or None when nothing was written (unset, unknown mode, no
    config home, or `slack` without `SLACK_WEBHOOK_URL`). Never raises: a read-only or
    missing config directory must not keep the service from starting.
    """
    mode = (settings.castline_notify or "").strip().lower()
    if not mode:
        return None
    if mode not in ("github", "slack"):
        log.warning("notify_config_skipped", reason="CASTLINE_NOTIFY must be github or slack")
        return None
    if mode == "slack" and not settings.slack_webhook_url:
        log.warning("notify_config_skipped", reason="CASTLINE_NOTIFY=slack needs SLACK_WEBHOOK_URL")
        return None
    if not settings.xdg_config_home:
        log.warning("notify_config_skipped", reason="XDG_CONFIG_HOME is not set")
        return None
    path = Path(settings.xdg_config_home) / "sdlc-foundry" / "notify.yaml"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(notify_yaml(mode), encoding="utf-8")
    except OSError as exc:
        log.warning("notify_config_failed", path=str(path), error=str(exc))
        return None
    log.info("notify_config_written", path=str(path), mode=mode)
    return path
