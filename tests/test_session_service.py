"""Session lifecycle and the scheduled sweeps."""

from __future__ import annotations

from datetime import timedelta

import pytest
from tests.conftest import WINDOW_HOURS, FakeUser

from feedback_bot.db import repositories as repo
from feedback_bot.db.models import SessionStatus
from feedback_bot.scheduler.jobs import FeedbackScheduler
from feedback_bot.services.session_service import (
    SessionNotFoundError,
    SessionStateError,
    close_feedback,
    open_feedback,
    publish_report,
)


@pytest.fixture
def users(fake_bot, seeded):
    fake_bot.users = {user_id: FakeUser(user_id) for user_id in seeded.student_discord_ids}
    return fake_bot.users


async def add_ratings(database, session_id, ratings):
    async with database.session() as db:
        for index, rating in enumerate(ratings):
            await repo.insert_response(
                db,
                session_id=session_id,
                student_id=None,
                student_hash=f"hash-{session_id}-{index}",
                rating=rating,
                comment=None,
            )


async def test_open_feedback_sets_the_window(database, fake_bot, seeded, users, now):
    training, report = await open_feedback(fake_bot, seeded.session_id, now=now)
    assert training.status is SessionStatus.OPEN
    assert training.opened_at == now
    assert training.closes_at == now + timedelta(hours=WINDOW_HOURS)
    assert report.delivered == 3


async def test_open_feedback_is_not_repeatable(database, fake_bot, seeded, users, now):
    await open_feedback(fake_bot, seeded.session_id, now=now)
    with pytest.raises(SessionStateError, match="already open"):
        await open_feedback(fake_bot, seeded.session_id, now=now)


async def test_open_feedback_rejects_a_closed_session(database, fake_bot, seeded, users, now):
    await open_feedback(fake_bot, seeded.session_id, now=now)
    await close_feedback(fake_bot, seeded.session_id, now=now)
    with pytest.raises(SessionStateError, match="already closed"):
        await open_feedback(fake_bot, seeded.session_id, now=now)


async def test_unknown_session_is_reported_clearly(fake_bot):
    with pytest.raises(SessionNotFoundError):
        await open_feedback(fake_bot, 4242)


async def test_close_feedback_builds_the_summary(database, fake_bot, open_session, now):
    await add_ratings(database, open_session.session_id, [10, 9, 0])
    training, embed = await close_feedback(fake_bot, open_session.session_id, now=now)
    assert training.status is SessionStatus.CLOSED
    assert training.closed_at == now
    # 2 promoters, 1 detractor of 3 -> 33.3
    assert any(field.value.strip("*") == "+33.3" for field in embed.fields)
    assert fake_bot.channel_messages == []  # not posted unless asked


async def test_close_feedback_can_publish_the_report(database, fake_bot, open_session, now):
    await add_ratings(database, open_session.session_id, [10, 10])
    await close_feedback(fake_bot, open_session.session_id, now=now, post_report=True)
    assert len(fake_bot.channel_messages) == 1
    assert "Intro to asyncio" in fake_bot.channel_messages[0]["embed"].title


async def test_closing_twice_is_refused(database, fake_bot, open_session, now):
    await close_feedback(fake_bot, open_session.session_id, now=now)
    with pytest.raises(SessionStateError, match="already closed"):
        await close_feedback(fake_bot, open_session.session_id, now=now)


async def test_publish_report_without_a_channel_returns_none(fake_bot, fake_settings):
    fake_settings.mentors_channel_id = None
    assert await publish_report(fake_bot, embed=None, session_id=1) is None


async def test_scheduler_opens_due_sessions_then_closes_expired_ones(
    database, fake_bot, seeded, users, now
):
    scheduler = FeedbackScheduler(fake_bot)

    assert await scheduler.open_due_sessions(now) == 1
    async with database.session() as db:
        assert (await repo.get_session(db, seeded.session_id)).status is SessionStatus.OPEN

    # Nothing left to open, and nothing expired yet.
    assert await scheduler.open_due_sessions(now) == 0
    assert await scheduler.close_expired_sessions(now) == 0

    later = now + timedelta(hours=WINDOW_HOURS, minutes=1)
    assert await scheduler.close_expired_sessions(later) == 1
    async with database.session() as db:
        assert (await repo.get_session(db, seeded.session_id)).status is SessionStatus.CLOSED
    # Closing automatically reports to the mentors channel.
    assert len(fake_bot.channel_messages) >= 1


async def test_scheduler_tick_survives_a_failing_sweep(fake_bot, monkeypatch, seeded, users):
    """A broken sweep must not kill the recurring job."""
    scheduler = FeedbackScheduler(fake_bot)

    async def boom(_now):
        raise RuntimeError("database is down")

    monkeypatch.setattr(scheduler, "open_due_sessions", boom)
    await scheduler.tick()  # must not raise
