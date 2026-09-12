"""Prompt delivery: DMs, the channel fallback, and failure reporting."""

from __future__ import annotations

from tests.conftest import MENTORS_CHANNEL_ID, FakeUser

from feedback_bot.bot.delivery import dispatch_feedback_prompt
from feedback_bot.db import repositories as repo
from feedback_bot.services.session_service import open_feedback


async def students_of(database, cohort_id):
    async with database.session() as db:
        return list(await repo.list_active_students(db, cohort_id=cohort_id))


async def training_of(database, session_id):
    async with database.session() as db:
        return await repo.get_session(db, session_id)


async def test_every_student_is_dmed(database, fake_bot, open_session):
    fake_bot.users = {user_id: FakeUser(user_id) for user_id in open_session.student_discord_ids}
    report = await dispatch_feedback_prompt(
        fake_bot,
        await training_of(database, open_session.session_id),
        await students_of(database, open_session.cohort_id),
        fallback_channel_id=MENTORS_CHANNEL_ID,
    )
    assert (report.attempted, report.delivered, report.failed) == (3, 3, 0)
    assert report.fallback_used is False
    assert fake_bot.channel_messages == []
    assert all(len(user.messages) == 1 for user in fake_bot.users.values())


async def test_closed_dms_fall_back_to_a_channel_post(database, fake_bot, open_session):
    blocked = open_session.student_discord_ids[2]
    fake_bot.users = {
        user_id: FakeUser(user_id, dms_closed=user_id == blocked)
        for user_id in open_session.student_discord_ids
    }
    report = await dispatch_feedback_prompt(
        fake_bot,
        await training_of(database, open_session.session_id),
        await students_of(database, open_session.cohort_id),
        fallback_channel_id=MENTORS_CHANNEL_ID,
    )
    assert (report.delivered, report.failed) == (2, 1)
    assert report.failures == [(blocked, "DMs closed")]
    assert report.fallback_used is True
    assert report.fallback_message_id is not None

    posted = fake_bot.channel_messages[-1]
    assert f"<@{blocked}>" in posted["content"]
    # The fallback carries the same button, so the student can still answer.
    assert posted["view"].children[0].custom_id == f"feedback:session:{open_session.session_id}"


async def test_failures_are_reported_when_no_fallback_channel_exists(
    database, fake_bot, open_session
):
    fake_bot.users = {
        user_id: FakeUser(user_id, dms_closed=True) for user_id in open_session.student_discord_ids
    }
    report = await dispatch_feedback_prompt(
        fake_bot,
        await training_of(database, open_session.session_id),
        await students_of(database, open_session.cohort_id),
        fallback_channel_id=None,
    )
    assert report.delivered == 0
    assert report.failed == 3
    assert report.fallback_used is False
    assert "3 DM failure(s)" in report.summary()


async def test_unresolvable_users_are_recorded_not_raised(database, fake_bot, open_session):
    # No users registered at all: every lookup fails.
    fake_bot.users = {}
    report = await dispatch_feedback_prompt(
        fake_bot,
        await training_of(database, open_session.session_id),
        await students_of(database, open_session.cohort_id),
        fallback_channel_id=MENTORS_CHANNEL_ID,
    )
    assert report.delivered == 0
    assert {reason for _, reason in report.failures} == {"user not found"}


async def test_opening_a_session_stores_the_fallback_message_id(database, fake_bot, seeded):
    blocked = seeded.student_discord_ids[0]
    fake_bot.users = {
        user_id: FakeUser(user_id, dms_closed=user_id == blocked)
        for user_id in seeded.student_discord_ids
    }
    training, report = await open_feedback(fake_bot, seeded.session_id)
    assert report.fallback_used is True
    async with database.session() as db:
        stored = await repo.get_session(db, seeded.session_id)
    assert stored.prompt_message_id == report.fallback_message_id
    assert training.closes_at is not None
