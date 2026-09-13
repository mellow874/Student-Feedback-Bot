"""Materialising the timetable into real sessions."""

from __future__ import annotations

from datetime import UTC, datetime, time, timedelta

from sqlalchemy import select
from tests.conftest import FakeUser

from feedback_bot.db import repositories as repo
from feedback_bot.db.models import Session, SessionStatus
from feedback_bot.scheduler.jobs import FeedbackScheduler
from feedback_bot.services.timetable import materialise_timetable
from feedback_bot.timeutils import ensure_aware

# The seeded timetable is Mondays 10:00-11:00 SAST.
MONDAY_9AM_SAST = datetime(2026, 9, 14, 7, 0, tzinfo=UTC)
CLASS_ENDS = datetime(2026, 9, 14, 9, 0, tzinfo=UTC)  # 11:00 SAST


async def timetable(database, seeded, *, days=(0,), start=time(10, 0), minutes=60, anonymous=False):
    """Timetable the seeded cohort's module on the given weekdays."""
    created = []
    async with database.session() as db:
        for weekday in days:
            created.append(
                await repo.create_recurring_class(
                    db,
                    title="Week 1",
                    cohort_id=seeded.cohort_id,
                    module_id=seeded.module_id,
                    mentor_id=seeded.mentor_id,
                    weekday=weekday,
                    start_time=start,
                    duration_minutes=minutes,
                    anonymous=anonymous,
                )
            )
        return [rule.id for rule in created]


async def sessions_of(database, *, rule_id=None):
    """Sessions created by the timetable (the `seeded` fixture has its own)."""
    async with database.session() as db:
        stmt = (
            select(Session)
            .where(Session.recurring_class_id.is_not(None))
            .order_by(Session.scheduled_end)
        )
        if rule_id is not None:
            stmt = stmt.where(Session.recurring_class_id == rule_id)
        return list((await db.scalars(stmt)).all())


async def run(database, tz, *, now, horizon=24):
    return await materialise_timetable(database, tz=tz, horizon_hours=horizon, now=now)


async def test_a_weekly_class_becomes_a_session(database, seeded, fake_settings):
    [rule_id] = await timetable(database, seeded)
    report = await run(database, fake_settings.tz, now=MONDAY_9AM_SAST - timedelta(hours=2))

    assert report.sessions_created == 1
    [training] = await sessions_of(database, rule_id=rule_id)
    # 10:00 SAST + 60 min = 11:00 SAST = 09:00 UTC.
    assert ensure_aware(training.scheduled_end) == CLASS_ENDS
    assert training.status is SessionStatus.SCHEDULED
    assert training.title == "Week 1 (Mon 14 Sep)"
    assert training.cohort_id == seeded.cohort_id
    assert training.mentor_id == seeded.mentor_id


async def test_running_the_sweep_again_creates_nothing(database, seeded, fake_settings):
    [rule_id] = await timetable(database, seeded)
    now = MONDAY_9AM_SAST - timedelta(hours=2)

    first = await run(database, fake_settings.tz, now=now)
    second = await run(database, fake_settings.tz, now=now + timedelta(minutes=1))
    third = await run(database, fake_settings.tz, now=now + timedelta(hours=1))

    assert first.sessions_created == 1
    assert second.sessions_created == 0
    assert third.sessions_created == 0
    assert len(await sessions_of(database, rule_id=rule_id)) == 1


async def test_three_days_a_week_produce_three_sessions(database, seeded, fake_settings):
    await timetable(database, seeded, days=(0, 1, 3))  # Mon, Tue, Thu
    report = await run(
        database, fake_settings.tz, now=MONDAY_9AM_SAST - timedelta(days=1), horizon=24 * 7
    )

    assert report.sessions_created == 3
    ends = [ensure_aware(training.scheduled_end) for training in await sessions_of(database)]
    assert [end.astimezone(fake_settings.tz).strftime("%a %H:%M") for end in ends] == [
        "Mon 11:00",
        "Tue 11:00",
        "Thu 11:00",
    ]


async def test_only_classes_inside_the_horizon_are_created(database, seeded, fake_settings):
    await timetable(database, seeded, days=(0,))
    # Tuesday morning with a 2-hour horizon: Monday's class is behind the
    # backfill window and next Monday's is far beyond the horizon.
    report = await run(
        database, fake_settings.tz, now=MONDAY_9AM_SAST + timedelta(days=1), horizon=2
    )
    assert report.sessions_created == 0
    assert await sessions_of(database) == []


async def test_a_removed_class_stops_being_materialised(database, seeded, fake_settings):
    [rule_id] = await timetable(database, seeded)
    async with database.session() as db:
        assert await repo.deactivate_recurring_class(db, rule_id=rule_id) is True

    report = await run(database, fake_settings.tz, now=MONDAY_9AM_SAST - timedelta(hours=2))
    assert report.sessions_created == 0
    assert await sessions_of(database) == []


async def test_an_anonymous_class_produces_anonymous_sessions(database, seeded, fake_settings):
    [rule_id] = await timetable(database, seeded, anonymous=True)
    await run(database, fake_settings.tz, now=MONDAY_9AM_SAST - timedelta(hours=2))
    [training] = await sessions_of(database, rule_id=rule_id)
    assert training.anonymous is True


async def test_a_class_missed_during_an_outage_is_backfilled(database, seeded, fake_settings):
    """The bot was down when the class ended; feedback should still be collected."""
    [rule_id] = await timetable(database, seeded)
    # Start up two hours after the class finished.
    report = await run(database, fake_settings.tz, now=MONDAY_9AM_SAST + timedelta(hours=2))
    assert report.sessions_created == 1
    [training] = await sessions_of(database, rule_id=rule_id)
    assert ensure_aware(training.scheduled_end) == CLASS_ENDS


async def test_the_scheduler_materialises_then_opens_in_one_tick(
    database, fake_bot, seeded, fake_settings
):
    """A class that just ended is created and prompted for in the same sweep."""
    await timetable(database, seeded)
    fake_bot.users = {user_id: FakeUser(user_id) for user_id in seeded.student_discord_ids}
    scheduler = FeedbackScheduler(fake_bot)
    just_after = CLASS_ENDS + timedelta(minutes=1)

    assert await scheduler.materialise_timetable(just_after) == 1
    assert await scheduler.open_due_sessions(just_after) == 2  # the timetabled one + the fixture's

    # The timetabled session is open (sessions_of only returns those)...
    [timetabled] = await sessions_of(database)
    assert timetabled.status is SessionStatus.OPEN
    # ...and every student was prompted for both it and the fixture's session.
    assert all(len(user.messages) == 2 for user in fake_bot.users.values())
