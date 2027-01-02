"""Configuration, read exclusively from environment variables."""

from __future__ import annotations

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
    castline_claude_auth: Literal["subscription", "api-key"] = "subscription"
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

    def missing(self) -> list[str]:
        """Names of required environment variables that are unset or empty."""
        claude = "CLAUDE_CODE_OAUTH_TOKEN"
        if self.castline_claude_auth == "api-key":
            claude = "ANTHROPIC_API_KEY"
        names = [claude if n == "CLAUDE_CODE_OAUTH_TOKEN" else n for n in REQUIRED]
        return [name for name in names if not getattr(self, name.lower())]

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
