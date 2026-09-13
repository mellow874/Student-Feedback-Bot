"""Application configuration, loaded from the environment / .env."""

from __future__ import annotations

from functools import lru_cache
from typing import Annotated, Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Guilds + GuildMembers + DirectMessages is all the bot needs; these are the
# permission bits it needs in-guild (view channel, send messages, embed links,
# attach files, read history).
INVITE_PERMISSIONS = 117760


class Settings(BaseSettings):
    """Runtime configuration. Every field maps to an upper-case env var."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # --- Discord -------------------------------------------------------------
    discord_token: SecretStr
    discord_client_id: int
    guild_id: int
    admin_role_id: int
    mentor_role_id: int
    mentors_channel_id: int | None = None
    student_fallback_channel_id: int | None = None

    # --- Database ------------------------------------------------------------
    database_url: str

    # --- Privacy / behaviour -------------------------------------------------
    hash_secret: SecretStr
    feedback_window_hours: Annotated[int, Field(ge=1, le=24 * 30)] = 48
    min_aggregate_count: Annotated[int, Field(ge=1)] = 3
    # Feedback is anonymous unless someone deliberately asks otherwise.
    default_anonymous: bool = True
    timezone: str = "Africa/Johannesburg"
    scheduler_interval_seconds: Annotated[int, Field(ge=10, le=3600)] = 60
    timetable_horizon_hours: Annotated[int, Field(ge=1, le=24 * 14)] = 24

    # --- Logging -------------------------------------------------------------
    log_level: str = "INFO"
    log_json: bool = True

    @field_validator(
        "mentors_channel_id",
        "student_fallback_channel_id",
        mode="before",
    )
    @classmethod
    def _blank_to_none(cls, value: Any) -> Any:
        """Treat an empty env var (``FOO=``) as unset rather than a parse error."""
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("database_url")
    @classmethod
    def _require_async_driver(cls, value: str) -> str:
        """Force the asyncpg driver; a sync URL would deadlock the event loop."""
        if value.startswith("postgresql+asyncpg://"):
            return value
        if value.startswith("postgresql://"):
            return value.replace("postgresql://", "postgresql+asyncpg://", 1)
        if value.startswith("postgres://"):
            return value.replace("postgres://", "postgresql+asyncpg://", 1)
        raise ValueError("DATABASE_URL must be a PostgreSQL URL (postgresql+asyncpg://...)")

    @field_validator("hash_secret")
    @classmethod
    def _reject_empty_secret(cls, value: SecretStr) -> SecretStr:
        if not value.get_secret_value().strip():
            raise ValueError("HASH_SECRET must not be empty")
        return value

    @field_validator("timezone")
    @classmethod
    def _known_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            # ZoneInfoNotFoundError is a KeyError, which pydantic would let
            # escape as a raw traceback instead of a field error.
            raise ValueError(f"Unknown timezone {value!r}") from exc
        return value

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.timezone)

    @property
    def fallback_channel_id(self) -> int | None:
        """Channel used to prompt students whose DMs are closed."""
        return self.student_fallback_channel_id or self.mentors_channel_id

    @property
    def invite_url(self) -> str:
        return (
            "https://discord.com/api/oauth2/authorize"
            f"?client_id={self.discord_client_id}"
            f"&permissions={INVITE_PERMISSIONS}"
            "&scope=bot%20applications.commands"
        )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Load settings once per process."""
    # Values come from the environment / .env, so no arguments are passed here.
    return Settings()
