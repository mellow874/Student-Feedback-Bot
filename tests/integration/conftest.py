"""Fixtures for the PostgreSQL integration suite.

Skipped unless ``TEST_DATABASE_URL`` points at a live database, e.g.::

    docker compose up -d postgres
    TEST_DATABASE_URL=postgresql+asyncpg://feedback:feedback@localhost:5432/feedback \
        pytest -m integration

The schema is created by running the committed Alembic migrations, so the
migrations themselves are covered too. The mocked discord.py client is the same
one the unit suite uses.
"""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from pathlib import Path
from types import SimpleNamespace

import pytest
import pytest_asyncio
from alembic import command
from alembic.config import Config
from sqlalchemy import text
from tests.conftest import FakeUser, make_fake_bot, make_settings

from feedback_bot.db.engine import Database

__all__ = ["FakeUser", "requires_postgres"]

PROJECT_ROOT = Path(__file__).resolve().parents[2]
TEST_DATABASE_URL = os.getenv("TEST_DATABASE_URL", "")
TABLES = ("feedback_responses", "sessions", "students", "modules", "mentors", "cohorts")

requires_postgres = pytest.mark.skipif(
    not TEST_DATABASE_URL, reason="set TEST_DATABASE_URL to run the integration suite"
)


def _normalise(url: str) -> str:
    if url.startswith("postgresql://"):
        return url.replace("postgresql://", "postgresql+asyncpg://", 1)
    return url


@pytest.fixture(scope="session")
def migrated_database_url() -> str:
    """Apply the committed migrations to the test database once per session."""
    if not TEST_DATABASE_URL:
        pytest.skip("set TEST_DATABASE_URL to run the integration suite")

    url = _normalise(TEST_DATABASE_URL)
    config = Config(str(PROJECT_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(PROJECT_ROOT / "migrations"))
    previous = os.environ.get("DATABASE_URL")
    os.environ["DATABASE_URL"] = url
    try:
        command.upgrade(config, "head")
    finally:
        if previous is None:
            os.environ.pop("DATABASE_URL", None)
        else:
            os.environ["DATABASE_URL"] = previous
    return url


@pytest_asyncio.fixture
async def pg_database(migrated_database_url: str) -> AsyncIterator[Database]:
    """A clean database for each test."""
    database = Database.from_url(migrated_database_url)
    async with database.session() as db:
        await db.execute(text(f"TRUNCATE {', '.join(TABLES)} RESTART IDENTITY CASCADE"))
    yield database
    await database.dispose()


@pytest.fixture
def fake_settings() -> SimpleNamespace:
    return make_settings(hash_secret=SimpleNamespace(get_secret_value=lambda: "integration-secret"))


@pytest.fixture
def fake_bot(pg_database: Database, fake_settings: SimpleNamespace):
    """The shared mocked client, backed by PostgreSQL."""
    return make_fake_bot(pg_database, fake_settings)
