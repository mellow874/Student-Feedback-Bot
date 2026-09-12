"""Configuration loading, coercion and validation."""

from __future__ import annotations

import pytest
from pydantic import ValidationError as PydanticValidationError

from feedback_bot.config import INVITE_PERMISSIONS, Settings

BASE_ENV = {
    "DISCORD_TOKEN": "token",
    "DISCORD_CLIENT_ID": "123",
    "GUILD_ID": "456",
    "ADMIN_ROLE_ID": "111",
    "MENTOR_ROLE_ID": "222",
    "DATABASE_URL": "postgresql+asyncpg://u:p@localhost:5432/db",
    "HASH_SECRET": "secret",
}


def build(monkeypatch, **overrides) -> Settings:
    for key, value in {**BASE_ENV, **overrides}.items():
        if value is None:
            monkeypatch.delenv(key, raising=False)
        else:
            monkeypatch.setenv(key, value)
    # Ignore any .env sitting in the working directory during tests.
    return Settings(_env_file=None)


def test_defaults_match_the_brief(monkeypatch):
    settings = build(monkeypatch)
    assert settings.feedback_window_hours == 48
    assert settings.timezone == "Africa/Johannesburg"
    assert settings.tz.key == "Africa/Johannesburg"
    assert settings.min_aggregate_count == 3


@pytest.mark.parametrize(
    "url",
    ["postgresql://u:p@host/db", "postgres://u:p@host/db", "postgresql+asyncpg://u:p@host/db"],
)
def test_database_url_is_coerced_to_the_async_driver(monkeypatch, url):
    assert build(monkeypatch, DATABASE_URL=url).database_url.startswith("postgresql+asyncpg://")


def test_non_postgres_urls_are_rejected(monkeypatch):
    with pytest.raises(PydanticValidationError, match="PostgreSQL"):
        build(monkeypatch, DATABASE_URL="sqlite:///local.db")


def test_blank_optional_channel_ids_are_treated_as_unset(monkeypatch):
    settings = build(monkeypatch, MENTORS_CHANNEL_ID="", STUDENT_FALLBACK_CHANNEL_ID="  ")
    assert settings.mentors_channel_id is None
    assert settings.fallback_channel_id is None


def test_fallback_channel_defaults_to_the_mentors_channel(monkeypatch):
    settings = build(monkeypatch, MENTORS_CHANNEL_ID="777")
    assert settings.fallback_channel_id == 777
    explicit = build(monkeypatch, MENTORS_CHANNEL_ID="777", STUDENT_FALLBACK_CHANNEL_ID="888")
    assert explicit.fallback_channel_id == 888


def test_empty_hash_secret_is_rejected(monkeypatch):
    with pytest.raises(PydanticValidationError, match="HASH_SECRET"):
        build(monkeypatch, HASH_SECRET="   ")


def test_unknown_timezone_is_rejected_as_a_field_error(monkeypatch):
    with pytest.raises(PydanticValidationError, match="Unknown timezone"):
        build(monkeypatch, TIMEZONE="Mars/Olympus_Mons")


def test_missing_required_values_are_reported(monkeypatch):
    with pytest.raises(PydanticValidationError) as excinfo:
        build(monkeypatch, DISCORD_TOKEN=None)
    assert "discord_token" in str(excinfo.value)


def test_invite_url_carries_both_scopes_and_the_client_id(monkeypatch):
    url = build(monkeypatch).invite_url
    assert "client_id=123" in url
    assert f"permissions={INVITE_PERMISSIONS}" in url
    assert "scope=bot%20applications.commands" in url


def test_secrets_are_not_printed_by_accident(monkeypatch):
    settings = build(
        monkeypatch, DISCORD_TOKEN="super-secret-token", HASH_SECRET="super-secret-hash"
    )
    rendered = repr(settings)
    assert "super-secret-token" not in rendered
    assert "super-secret-hash" not in rendered
    assert settings.discord_token.get_secret_value() == "super-secret-token"
