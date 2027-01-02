"""Configuration, read exclusively from environment variables."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

REQUIRED = (
    "CASTLINE_REPOS",
    "CASTLINE_SYSTEM_REPO",
    "CPLAT_RUNS_REPO",
    "CASTLINE_GITHUB_APP_ID",
    "CASTLINE_GITHUB_APP_PRIVATE_KEY",
    "CASTLINE_WORKER_AUTH",
    "CLAUDE_CODE_OAUTH_TOKEN",
)


class Settings(BaseSettings):
    """Every variable is optional at construction; `missing()` names unset required ones."""

    model_config = SettingsConfigDict(env_file=None, extra="ignore", case_sensitive=False)

    castline_repos: str | None = None
    castline_system_repo: str | None = None
    cplat_runs_repo: str | None = None
    castline_github_app_id: str | None = None
    castline_github_app_private_key: str | None = None
    castline_worker_auth: str | None = None
    claude_code_oauth_token: str | None = None
    anthropic_api_key: str | None = None
    castline_claude_auth: str | None = None
    castline_daily_budget_usd: str | None = None
    castline_claude_expires_at: str | None = None
    castline_state_dir: Path = Field(default=Path("/var/lib/castline"))
    castline_tick_seconds: int = 60
    xdg_config_home: str | None = None
    cplat_smtp_password: str | None = None
    castline_notify: str | None = None
    slack_webhook_url: str | None = None

    @property
    def repos(self) -> list[str]:
        """The line repos of `CASTLINE_REPOS` (comma-separated), in order, without blanks."""
        return [r.strip() for r in (self.castline_repos or "").split(",") if r.strip()]

    @property
    def castline_line_repo(self) -> str | None:
        """The line repo control serves: the first of `CASTLINE_REPOS` (M1 serves one)."""
        repos = self.repos
        return repos[0] if repos else None

    @property
    def auth_mode(self) -> Literal["subscription", "api-key"] | None:
        """The Claude auth mode (trimmed, lower-cased); None when unset or not a known mode."""
        value = (self.castline_claude_auth or "").strip().lower()
        if value == "subscription":
            return "subscription"
        if value == "api-key":
            return "api-key"
        return None

    @property
    def daily_budget_usd(self) -> float | None:
        """`CASTLINE_DAILY_BUDGET_USD` as a positive finite number, else None."""
        try:
            value = float((self.castline_daily_budget_usd or "").strip())
        except ValueError:
            return None
        return value if math.isfinite(value) and value > 0 else None

    def missing(self) -> list[str]:
        """Names of required environment variables that are unset or empty."""
        mode = self.auth_mode
        names: list[str] = []
        for name in REQUIRED:
            if name != "CLAUDE_CODE_OAUTH_TOKEN":
                names.append(name)
            elif mode is None:
                names.append("CASTLINE_CLAUDE_AUTH")
            elif mode == "api-key":
                names.append("ANTHROPIC_API_KEY")
            else:
                names.append(name)
        return [name for name in names if not self._value(name)]

    def _value(self, name: str) -> object:
        if name == "CASTLINE_CLAUDE_AUTH":
            return self.auth_mode
        return getattr(self, name.lower())

    @property
    def xdg_state(self) -> Path:
        return self.castline_state_dir / "xdg-state"

    @property
    def clones(self) -> Path:
        return self.castline_state_dir / "clones"

    @property
    def workers(self) -> Path:
        return self.castline_state_dir / "workers"

    @property
    def slot_labels(self) -> Path:
        return self.castline_state_dir / "slot-labels.json"

    @property
    def outcomes(self) -> Path:
        return self.castline_state_dir / "outcomes"
