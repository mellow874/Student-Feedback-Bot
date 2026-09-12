"""End-to-end: schedule -> auto-open -> DM -> modal submit -> NPS -> close -> report.

Runs against a real PostgreSQL database (schema applied by the committed
migrations) with a mocked discord.py client.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest
from tests.integration.conftest import FakeUser, requires_postgres

from feedback_bot.analytics.summary import format_count
from feedback_bot.bot.views import FeedbackModal
from feedback_bot.db import repositories as repo
from feedback_bot.db.models import SessionStatus
from feedback_bot.scheduler.jobs import FeedbackScheduler
from feedback_bot.services.reporting import summarise_session

pytestmark = [pytest.mark.integration, requires_postgres]

MENTOR_ID = 900
STUDENT_IDS = (101, 102, 103)


async def seed(database, *, anonymous: bool = False, ends_in: timedelta = timedelta(minutes=-1)):
    now = datetime.now(UTC)
    async with database.session() as db:
        cohort = await repo.create_cohort(db, name="Cohort 7", start_date=now.date())
        module = await repo.create_module(db, name="Async Python", cohort_id=cohort.id)
        mentor = await repo.create_mentor(db, discord_user_id=MENTOR_ID, display_name="Mentor M")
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
            scheduled_end=now + ends_in,
            anonymous=anonymous,
        )
        return SimpleNamespace(cohort_id=cohort.id, session_id=training.id, module_id=module.id)


def fake_interaction(bot, user_id: int):
    interaction = MagicMock(spec=discord.Interaction)
    interaction.client = bot
    interaction.user = SimpleNamespace(id=user_id)
    interaction.response = MagicMock()
    interaction.response.is_done.return_value = False
    interaction.response.send_message = AsyncMock()
    interaction.followup = MagicMock()
    interaction.followup.send = AsyncMock()
    return interaction


async def submit_via_modal(bot, session_id: int, user_id: int, rating: str, comment: str = ""):
    """Drive the real modal, as a student tapping "Give feedback" would."""
    modal = FeedbackModal(session_id=session_id, session_title="Intro to asyncio")
    # Discord populates these from the submitted payload; set them directly.
    modal.rating._value = rating
    modal.comment._value = comment
    interaction = fake_interaction(bot, user_id)
    await modal.on_submit(interaction)
    return interaction.response.send_message.await_args.args[0]


async def test_full_feedback_cycle(fake_bot, pg_database):
    data = await seed(pg_database)
    students = {user_id: FakeUser(user_id) for user_id in STUDENT_IDS}
    students[STUDENT_IDS[2]].dms_closed = True  # one student has DMs closed
    fake_bot.users = dict(students)

    # 1. The scheduler notices the session has ended and opens feedback.
    scheduler = FeedbackScheduler(fake_bot)
    opened = await scheduler.open_due_sessions(datetime.now(UTC))
    assert opened == 1

    async with pg_database.session() as db:
        training = await repo.get_session(db, data.session_id)
        assert training.status is SessionStatus.OPEN
        assert training.closes_at is not None

    # 2. Two students were DM'd; the third fell back to the channel post.
    assert len(students[STUDENT_IDS[0]].messages) == 1
    assert len(students[STUDENT_IDS[1]].messages) == 1
    assert students[STUDENT_IDS[2]].messages == []
    fallback = fake_bot.channel_messages[-1]
    assert f"<@{STUDENT_IDS[2]}>" in fallback["content"]
    async with pg_database.session() as db:
        training = await repo.get_session(db, data.session_id)
        assert training.prompt_message_id is not None

    # The DM carries a working "Give feedback" button for this session.
    view = students[STUDENT_IDS[0]].messages[0]["view"]
    assert [item.custom_id for item in view.children] == [f"feedback:session:{data.session_id}"]

    # 3. Students submit through the modal.
    assert "recorded" in await submit_via_modal(fake_bot, data.session_id, 101, "10", "Loved it")
    assert "recorded" in await submit_via_modal(fake_bot, data.session_id, 102, "7")

    # 4. A second submission from the same student is refused.
    message = await submit_via_modal(fake_bot, data.session_id, 101, "0", "changed my mind")
    assert "already submitted" in message.lower()

    # 5. An invalid rating is rejected with a clear message.
    message = await submit_via_modal(fake_bot, data.session_id, 103, "eleven")
    assert "between 0 and 10" in message

    # 6. Analytics: 1 promoter, 1 passive -> NPS 50.0, 2 of 3 students responded.
    async with pg_database.session() as db:
        training = await repo.get_session(db, data.session_id)
        summary = await summarise_session(db, training)
    assert summary.responses == 2
    assert summary.nps.score == 50.0
    assert summary.enrolled == 3
    assert summary.response_rate == 66.7
    assert [entry.comment for entry in summary.recent_comments] == ["Loved it"]
    assert summary.recent_comments[0].display_name == "Student 1"

    # 7. The window expires; the scheduler closes it and reports to mentors.
    closed = await scheduler.close_expired_sessions(datetime.now(UTC) + timedelta(hours=49))
    assert closed == 1
    async with pg_database.session() as db:
        training = await repo.get_session(db, data.session_id)
        assert training.status is SessionStatus.CLOSED
    report = fake_bot.channel_messages[-1]["embed"]
    assert "Intro to asyncio" in report.title
    assert any(field.value.strip("*") == "+50.0" for field in report.fields)

    # 8. Feedback after closing is refused.
    message = await submit_via_modal(fake_bot, data.session_id, 103, "9")
    assert "closed" in message.lower()


async def test_anonymous_session_keeps_no_identity(fake_bot, pg_database):
    data = await seed(pg_database, anonymous=True)
    fake_bot.users = {user_id: FakeUser(user_id) for user_id in STUDENT_IDS}

    scheduler = FeedbackScheduler(fake_bot)
    await scheduler.open_due_sessions(datetime.now(UTC))

    await submit_via_modal(fake_bot, data.session_id, 101, "10", "Candid feedback")
    await submit_via_modal(fake_bot, data.session_id, 102, "9")

    async with pg_database.session() as db:
        training = await repo.get_session(db, data.session_id)
        rows = await repo.recent_responses(db, repo.scope_session(training))
        summary = await summarise_session(db, training, min_aggregate_count=3)

    assert all(row.display_name is None for row in rows)
    assert {row.rating for row in rows} == {9, 10}
    assert summary.anonymous is True
    assert summary.nps.score == 100.0
    # Two promoters is below the masking threshold.
    assert format_count(summary.nps.promoters, anonymous=True) == "<3"

    # A duplicate is still caught, by hash alone.
    message = await submit_via_modal(fake_bot, data.session_id, 101, "0")
    assert "already submitted" in message.lower()

    # And the export carries no identity.
    async with pg_database.session() as db:
        exported = await repo.export_rows_for_cohort(db, cohort_id=data.cohort_id)
    assert exported
    assert all(row.student_discord_id is None for row in exported)


async def test_scheduler_ignores_sessions_that_have_not_ended(fake_bot, pg_database):
    await seed(pg_database, ends_in=timedelta(hours=2))
    fake_bot.users = {user_id: FakeUser(user_id) for user_id in STUDENT_IDS}
    scheduler = FeedbackScheduler(fake_bot)
    assert await scheduler.open_due_sessions(datetime.now(UTC)) == 0
    assert fake_bot.channel_messages == []
