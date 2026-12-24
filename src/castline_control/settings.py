"""Configuration, read exclusively from environment variables."""

from __future__ import annotations

from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

REQUIRED = (
    "CASTLINE_LINE_REPO",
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

    castline_line_repo: str | None = None
    castline_system_repo: str | None = None
    cplat_runs_repo: str | None = None
    castline_github_app_id: str | None = None
    castline_github_app_private_key: str | None = None
    castline_worker_auth: str | None = None
    claude_code_oauth_token: str | None = None
    castline_claude_expires_at: str | None = None
    castline_state_dir: Path = Field(default=Path("/var/lib/castline"))
    castline_tick_seconds: int = 60
    xdg_config_home: str | None = None
    cplat_smtp_password: str | None = None

    def missing(self) -> list[str]:
        """Names of required environment variables that are unset or empty."""
        return [name for name in REQUIRED if not getattr(self, name.lower())]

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
    def outcomes(self) -> Path:
        return self.castline_state_dir / "outcomes"
