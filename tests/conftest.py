"""Shared fixtures.

Unit tests run against a file-backed SQLite database created from the same
``Base.metadata`` as production, so constraint-level behaviour -- in particular
the ``(session_id, student_hash)`` unique constraint -- is genuinely exercised
without needing a server. ``tests/integration`` runs the same code against a
real PostgreSQL instance.

Each fixture commits through its own session, exactly as a command would, so
tests see the same visibility rules as the running bot.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from zoneinfo import ZoneInfo

import discord
import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from feedback_bot.db import repositories as repo
from feedback_bot.db.engine import Database
from feedback_bot.db.models import Base

SECRET = "test-secret"
WINDOW_HOURS = 48
STUDENT_IDS = (101, 102, 103)
OUTSIDER_ID = 999
MENTORS_CHANNEL_ID = 777


@dataclass(frozen=True)
class Seeded:
    """Ids of the demo rows created by the ``seeded`` fixture."""

    cohort_id: int
    module_id: int
    mentor_id: int
    mentor_discord_id: int
    session_id: int
    student_discord_ids: tuple[int, ...]


@pytest_asyncio.fixture
async def database(tmp_path) -> AsyncIterator[Database]:
    """A fresh SQLite database per test, with the production schema."""
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'test.db'}")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield Database(engine=engine, sessionmaker=async_sessionmaker(engine, expire_on_commit=False))
    await engine.dispose()


@pytest.fixture
def now() -> datetime:
    return datetime(2026, 9, 12, 16, 0, tzinfo=UTC)


@pytest_asyncio.fixture
async def seeded(database: Database, now: datetime) -> Seeded:
    """One cohort, module, mentor, three students and a SCHEDULED session."""
    async with database.session() as db:
        cohort = await repo.create_cohort(db, name="Cohort 7", start_date=now.date())
        module = await repo.create_module(db, name="Async Python", cohort_id=cohort.id)
        mentor = await repo.create_mentor(db, discord_user_id=900, display_name="Mentor M")
        for index, user_id in enumerate(STUDENT_IDS, start=1):
            await repo.enrol_student(
                db, discord_user_id=user_id, cohort_id=cohort.id, display_name=f"Student {index}"
            )
        training = await repo.create_session(
            db,
            title="Intro to asyncio",
            module_id=module.id,
            mentor_id=mentor.id,
            cohort_id=cohort.id,
            scheduled_end=now - timedelta(minutes=5),
        )
        return Seeded(
            cohort_id=cohort.id,
            module_id=module.id,
            mentor_id=mentor.id,
            mentor_discord_id=mentor.discord_user_id,
            session_id=training.id,
            student_discord_ids=STUDENT_IDS,
        )


@pytest_asyncio.fixture
async def open_session(database: Database, seeded: Seeded, now: datetime) -> Seeded:
    """The seeded session, with its feedback window open."""
    async with database.session() as db:
        training = await repo.get_session(db, seeded.session_id)
        assert training is not None
        repo.mark_open(training, now=now, window_hours=WINDOW_HOURS)
    return seeded


class FakeUser:
    """A DM target that records what it was sent, or refuses DMs."""

    def __init__(self, user_id: int, *, dms_closed: bool = False) -> None:
        self.id = user_id
        self.dms_closed = dms_closed
        self.messages: list[dict] = []

    async def send(self, *, embed=None, view=None, content=None):
        if self.dms_closed:
            raise discord.Forbidden(MagicMock(status=403), "Cannot send messages to this user")
        self.messages.append({"embed": embed, "view": view, "content": content})
        return MagicMock(id=1000 + len(self.messages))


def make_settings(**overrides) -> SimpleNamespace:
    """Stand-in for ``Settings`` with only what the services read."""
    values = {
        "hash_secret": SimpleNamespace(get_secret_value=lambda: SECRET),
        "feedback_window_hours": WINDOW_HOURS,
        "min_aggregate_count": 3,
        "default_anonymous": True,
        "mentors_channel_id": MENTORS_CHANNEL_ID,
        "student_fallback_channel_id": None,
        "fallback_channel_id": MENTORS_CHANNEL_ID,
        "guild_id": 1,
        "admin_role_id": 111,
        "mentor_role_id": 222,
        "timezone": "Africa/Johannesburg",
        "tz": ZoneInfo("Africa/Johannesburg"),
        "scheduler_interval_seconds": 60,
        "timetable_horizon_hours": 24,
    }
    return SimpleNamespace(**{**values, **overrides})


def make_fake_bot(database: Database, settings: SimpleNamespace):
    """A mocked discord.py client wired to a real database."""
    channel = MagicMock(spec=discord.TextChannel)
    channel.id = settings.mentors_channel_id
    sent: list[dict] = []

    async def channel_send(**kwargs):
        sent.append(kwargs)
        message = MagicMock()
        message.id = 5000 + len(sent)
        message.jump_url = f"https://discord.test/{message.id}"
        return message

    channel.send = AsyncMock(side_effect=channel_send)

    bot = MagicMock()
    bot.settings = settings
    bot.database = database
    bot.users = {}

    def get_user(user_id: int):
        return bot.users.get(user_id)

    async def fetch_user(user_id: int):
        user = bot.users.get(user_id)
        if user is None:
            raise discord.NotFound(MagicMock(status=404), "Unknown User")
        return user

    def get_channel(channel_id: int):
        return channel if channel_id == channel.id else None

    bot.get_user = get_user
    bot.fetch_user = AsyncMock(side_effect=fetch_user)
    bot.get_channel = get_channel
    bot.channel = channel
    bot.channel_messages = sent
    return bot


@pytest.fixture
def fake_settings() -> SimpleNamespace:
    return make_settings()


@pytest.fixture
def fake_bot(database: Database, fake_settings: SimpleNamespace):
    return make_fake_bot(database, fake_settings)
