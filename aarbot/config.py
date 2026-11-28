"""Configuration read from environment variables."""

import os
from collections.abc import Mapping
from dataclasses import dataclass, field

DEFAULT_BASE_URL = "https://openrouter.ai/api/v1"
DEFAULT_DATABASE_PATH = "data/aar.sqlite3"


class ConfigError(Exception):
    """A required setting is missing or invalid."""


@dataclass(frozen=True)
class Config:
    # Secrets are excluded from repr so that logging a Config cannot leak them.
    discord_token: str = field(repr=False)
    forum_channel_id: int
    database_path: str = DEFAULT_DATABASE_PATH
    manager_role_id: int | None = None
    ping_role_id: int | None = None
    openrouter_api_key: str = field(default="", repr=False)
    openrouter_model: str = ""
    openrouter_base_url: str = DEFAULT_BASE_URL

    @property
    def ai_enabled(self) -> bool:
        return bool(self.openrouter_api_key and self.openrouter_model)

    @classmethod
    def from_env(cls, env: Mapping[str, str] = os.environ) -> "Config":
        def text(name: str, default: str = "") -> str:
            return env.get(name, "").strip() or default

        def snowflake(name: str) -> int | None:
            value = text(name)
            if not value:
                return None
            if not value.isdigit():
                raise ConfigError(f"{name} must be a numeric Discord ID")
            return int(value)

        token = text("DISCORD_TOKEN")
        if not token:
            raise ConfigError("DISCORD_TOKEN is not set")
        forum_channel_id = snowflake("AAR_FORUM_CHANNEL_ID")
        if forum_channel_id is None:
            raise ConfigError("AAR_FORUM_CHANNEL_ID is not set")

        return cls(
            discord_token=token,
            forum_channel_id=forum_channel_id,
            database_path=text("DATABASE_PATH", DEFAULT_DATABASE_PATH),
            manager_role_id=snowflake("AAR_MANAGER_ROLE_ID"),
            ping_role_id=snowflake("AAR_PING_ROLE_ID"),
            openrouter_api_key=text("OPENROUTER_API_KEY"),
            openrouter_model=text("OPENROUTER_MODEL"),
            openrouter_base_url=text("OPENROUTER_BASE_URL", DEFAULT_BASE_URL),
        )
