"""Every slash command, driven end to end against a real schema.

The permission checks are covered in ``test_checks.py``; here the command
bodies themselves run, so a broken resolution or reply path fails a test rather
than a mentor's evening.
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest
from tests.conftest import FakeUser

from feedback_bot.bot.cogs import admin, feedback, nps, report
from feedback_bot.bot.cogs import session as session_cog
from feedback_bot.bot.common import CommandError
from feedback_bot.db import repositories as repo
from feedback_bot.db.models import SessionStatus
from feedback_bot.validation import ValidationError


def make_interaction(bot, user_id: int = 900):
    """An interaction that has already been deferred, as every command does."""
    interaction = MagicMock(spec=discord.Interaction)
    interaction.client = bot
    interaction.user = SimpleNamespace(id=user_id, display_name="Mentor M", mention=f"<@{user_id}>")
    interaction.response = MagicMock()
    interaction.response.defer = AsyncMock()
    interaction.response.is_done.return_value = True
    interaction.followup = MagicMock()
    interaction.followup.send = AsyncMock()
    return interaction


def text_of(interaction) -> str:
    call = interaction.followup.send.await_args
    return call.args[0] if call.args else call.kwargs.get("content", "")


def embed_of(interaction) -> discord.Embed:
    return interaction.followup.send.await_args.kwargs["embed"]


def member(user_id: int, name: str = "Student X"):
    return SimpleNamespace(id=user_id, display_name=name, mention=f"<@{user_id}>")


@pytest.fixture
def mentor_interaction(fake_bot):
    return make_interaction(fake_bot)


# --------------------------------------------------------------------------- #
# /session
# --------------------------------------------------------------------------- #
async def test_session_create(database, fake_bot, seeded, mentor_interaction):
    await session_cog.session_create.callback(
        mentor_interaction,
        title="  Advanced   asyncio ",
        module=str(seeded.module_id),
        cohort=str(seeded.cohort_id),
        mentor=str(seeded.mentor_id),
        end_time="2026-09-20 17:00",
        anonymous=True,
    )
    message = text_of(mentor_interaction)
    assert "Advanced asyncio" in message  # whitespace collapsed
    assert "anonymous" in message
    assert "3 active student(s)" in message

    async with database.session() as db:
        found = await repo.find_session(db, "Advanced asyncio")
    assert found is not None
    assert found.anonymous is True
    assert found.status is SessionStatus.SCHEDULED


async def test_session_create_rejects_an_unknown_cohort(fake_bot, seeded, mentor_interaction):
    with pytest.raises(CommandError, match="No cohort matches"):
        await session_cog.session_create.callback(
            mentor_interaction,
            title="X",
            module=str(seeded.module_id),
            cohort="Cohort 99",
            mentor=str(seeded.mentor_id),
            end_time="2026-09-20 17:00",
        )


async def test_session_create_rejects_a_bad_time(fake_bot, seeded, mentor_interaction):
    with pytest.raises(ValidationError, match="not a valid time"):
        await session_cog.session_create.callback(
            mentor_interaction,
            title="X",
            module=str(seeded.module_id),
            cohort=str(seeded.cohort_id),
            mentor=str(seeded.mentor_id),
            end_time="next tuesday",
        )


async def test_session_end_defaults_to_the_callers_latest_session(
    database, fake_bot, seeded, mentor_interaction
):
    fake_bot.users = {user_id: FakeUser(user_id) for user_id in seeded.student_discord_ids}
    await session_cog.session_end.callback(mentor_interaction)
    assert "now collecting feedback" in text_of(mentor_interaction)
    assert "DM'd 3/3" in text_of(mentor_interaction)
    async with database.session() as db:
        assert (await repo.get_session(db, seeded.session_id)).status is SessionStatus.OPEN


async def test_session_end_without_a_mentor_record_explains_itself(fake_bot, seeded):
    interaction = make_interaction(fake_bot, user_id=123456)
    with pytest.raises(CommandError, match="aren't registered as a mentor"):
        await session_cog.session_end.callback(interaction)


async def test_session_close_reports_the_summary(database, fake_bot, open_session):
    interaction = make_interaction(fake_bot)
    async with database.session() as db:
        await repo.insert_response(
            db,
            session_id=open_session.session_id,
            student_id=None,
            student_hash="h1",
            rating=10,
            comment="great",
        )
    await session_cog.session_close.callback(interaction)
    embed = embed_of(interaction)
    assert "Intro to asyncio" in embed.title
    async with database.session() as db:
        assert (await repo.get_session(db, open_session.session_id)).status is SessionStatus.CLOSED


# --------------------------------------------------------------------------- #
# /feedback, /nps, /report
# --------------------------------------------------------------------------- #
async def add_ratings(database, session_id, ratings, comment=None):
    async with database.session() as db:
        for index, rating in enumerate(ratings):
            await repo.insert_response(
                db,
                session_id=session_id,
                student_id=None,
                student_hash=f"h-{session_id}-{index}",
                rating=rating,
                comment=comment if index == 0 else None,
            )


async def test_feedback_recent_lists_responses(database, fake_bot, open_session):
    interaction = make_interaction(fake_bot)
    await add_ratings(database, open_session.session_id, [10, 6], comment="loved it")
    await feedback.feedback_recent.callback(interaction)
    embed = embed_of(interaction)
    assert "Intro to asyncio" in embed.title
    assert "loved it" in embed.description
    assert "10/10" in embed.description


async def test_feedback_recent_handles_an_empty_session(database, fake_bot, open_session):
    interaction = make_interaction(fake_bot)
    await feedback.feedback_recent.callback(interaction, session=str(open_session.session_id))
    assert "No responses yet" in embed_of(interaction).description


async def test_nps_session(database, fake_bot, open_session):
    interaction = make_interaction(fake_bot)
    await add_ratings(database, open_session.session_id, [10, 10, 0])
    await nps.nps_session.callback(interaction, session=str(open_session.session_id))
    fields = {field.name: field.value for field in embed_of(interaction).fields}
    assert fields["NPS"] == "**+33.3**"
    assert fields["Responses"] == "3"
    assert fields["Response rate"] == "100.0% of 3"


@pytest.mark.parametrize(
    ("command", "kwarg"),
    [(nps.nps_cohort, "cohort"), (nps.nps_module, "module"), (nps.nps_mentor, "mentor")],
)
async def test_nps_scopes(database, fake_bot, open_session, command, kwarg):
    interaction = make_interaction(fake_bot)
    await add_ratings(database, open_session.session_id, [9, 9])
    ids = {
        "cohort": open_session.cohort_id,
        "module": open_session.module_id,
        "mentor": open_session.mentor_id,
    }
    await command.callback(interaction, **{kwarg: str(ids[kwarg])})
    fields = {field.name: field.value for field in embed_of(interaction).fields}
    assert fields["NPS"] == "**+100.0**"


async def test_nps_range_includes_the_whole_end_day(database, fake_bot, open_session, now):
    interaction = make_interaction(fake_bot)
    await add_ratings(database, open_session.session_id, [10])
    day = now.strftime("%Y-%m-%d")
    await nps.nps_range.callback(interaction, start=day, end=day)
    fields = {field.name: field.value for field in embed_of(interaction).fields}
    assert fields["Responses"] == "1"


async def test_nps_range_rejects_a_backwards_range(fake_bot, open_session):
    interaction = make_interaction(fake_bot)
    with pytest.raises(ValidationError, match="must not be before"):
        await nps.nps_range.callback(interaction, start="2026-09-10", end="2026-09-01")


async def test_nps_unknown_scope_is_reported(fake_bot, seeded):
    interaction = make_interaction(fake_bot)
    with pytest.raises(CommandError, match="No session matches"):
        await nps.nps_session.callback(interaction, session="4242")


async def test_report_session_posts_to_the_mentors_channel(database, fake_bot, open_session):
    interaction = make_interaction(fake_bot)
    await add_ratings(database, open_session.session_id, [10, 9])
    await report.report_session.callback(interaction, session=str(open_session.session_id))
    assert len(fake_bot.channel_messages) == 1
    assert "Intro to asyncio" in fake_bot.channel_messages[0]["embed"].title
    assert "Report posted" in text_of(interaction)


async def test_report_without_a_channel_returns_the_embed(
    database, fake_bot, fake_settings, open_session
):
    fake_settings.mentors_channel_id = None
    interaction = make_interaction(fake_bot)
    await report.report_session.callback(interaction, session=str(open_session.session_id))
    assert "isn't configured" in text_of(interaction)


# --------------------------------------------------------------------------- #
# /admin
# --------------------------------------------------------------------------- #
async def test_admin_cohort_add_and_list(database, fake_bot, seeded):
    interaction = make_interaction(fake_bot)
    await admin.cohort_add.callback(
        interaction, name="Cohort 8", start_date="2026-10-01", end_date="2026-12-15"
    )
    assert "Created cohort **Cohort 8**" in text_of(interaction)

    listing = make_interaction(fake_bot)
    await admin.cohort_list.callback(listing)
    assert "Cohort 8" in text_of(listing)
    assert "3 active student(s)" in text_of(listing)


async def test_admin_cohort_add_rejects_duplicates_and_bad_dates(fake_bot, seeded):
    interaction = make_interaction(fake_bot)
    with pytest.raises(CommandError, match="already exists"):
        await admin.cohort_add.callback(interaction, name="Cohort 7", start_date="2026-10-01")
    with pytest.raises(CommandError, match="must not be before"):
        await admin.cohort_add.callback(
            make_interaction(fake_bot),
            name="Cohort 9",
            start_date="2026-10-01",
            end_date="2026-09-01",
        )


async def test_admin_module_add_and_list(database, fake_bot, seeded):
    interaction = make_interaction(fake_bot)
    await admin.module_add.callback(
        interaction, name="Testing in Python", cohort=str(seeded.cohort_id)
    )
    assert "Created module **Testing in Python**" in text_of(interaction)

    listing = make_interaction(fake_bot)
    await admin.module_list.callback(listing, cohort=str(seeded.cohort_id))
    assert "Testing in Python" in text_of(listing)
    assert "Async Python" in text_of(listing)


async def test_admin_mentor_add_and_list(database, fake_bot, seeded):
    interaction = make_interaction(fake_bot)
    await admin.mentor_add.callback(interaction, user=member(901, "New Mentor"))
    assert "Registered **New Mentor**" in text_of(interaction)

    with pytest.raises(CommandError, match="already registered"):
        await admin.mentor_add.callback(make_interaction(fake_bot), user=member(901, "New Mentor"))

    listing = make_interaction(fake_bot)
    await admin.mentor_list.callback(listing)
    assert "New Mentor" in text_of(listing)
    assert "Mentor M" in text_of(listing)


async def test_admin_enrol_and_unenrol(database, fake_bot, seeded):
    interaction = make_interaction(fake_bot)
    await admin.admin_enrol.callback(
        interaction, user=member(104, "Student 4"), cohort=str(seeded.cohort_id)
    )
    assert "4 active student(s)" in text_of(interaction)

    removal = make_interaction(fake_bot)
    await admin.admin_unenrol.callback(removal, user=member(104))
    assert "Unenrolled" in text_of(removal)

    repeat = make_interaction(fake_bot)
    await admin.admin_unenrol.callback(repeat, user=member(104))
    assert "no active enrolment" in text_of(repeat)


async def test_admin_privacy_switches_an_untouched_session(database, fake_bot, seeded):
    interaction = make_interaction(fake_bot)
    choice = discord.app_commands.Choice(name="anonymous", value="anonymous")
    await admin.admin_privacy.callback(interaction, session=str(seeded.session_id), mode=choice)
    assert "is now **anonymous**" in text_of(interaction)
    async with database.session() as db:
        assert (await repo.get_session(db, seeded.session_id)).anonymous is True

    with pytest.raises(CommandError, match="already anonymous"):
        await admin.admin_privacy.callback(
            make_interaction(fake_bot), session=str(seeded.session_id), mode=choice
        )


async def test_admin_privacy_is_locked_once_responses_exist(database, fake_bot, open_session):
    await add_ratings(database, open_session.session_id, [9])
    with pytest.raises(CommandError, match="privacy mode is locked"):
        await admin.admin_privacy.callback(
            make_interaction(fake_bot),
            session=str(open_session.session_id),
            mode=discord.app_commands.Choice(name="anonymous", value="anonymous"),
        )


async def test_admin_export_attaches_a_csv(database, fake_bot, open_session):
    await add_ratings(database, open_session.session_id, [10, 7], comment="excellent")
    interaction = make_interaction(fake_bot)
    await admin.admin_export.callback(interaction, cohort=str(open_session.cohort_id))

    kwargs = interaction.followup.send.await_args.kwargs
    assert "2 response(s) exported" in kwargs["content"]
    attachment = kwargs["file"]
    assert attachment.filename.startswith("feedback-cohort-7-")
    content = attachment.fp.read().decode("utf-8-sig")
    assert "session_id,session_title,module,mentor,cohort" in content
    assert "Intro to asyncio" in content
    assert "excellent" in content


async def test_admin_export_with_nothing_to_export(fake_bot, seeded):
    interaction = make_interaction(fake_bot)
    await admin.admin_export.callback(interaction, cohort=str(seeded.cohort_id))
    assert "no feedback to export yet" in text_of(interaction)


async def test_sessions_are_anonymous_by_default(database, fake_bot, seeded, mentor_interaction):
    """Nobody has to remember to tick the box; identified is the exception."""
    await session_cog.session_create.callback(
        mentor_interaction,
        title="Default privacy",
        module=str(seeded.module_id),
        cohort=str(seeded.cohort_id),
        mentor=str(seeded.mentor_id),
        end_time="2026-09-20 17:00",
    )
    assert "anonymous" in text_of(mentor_interaction)
    async with database.session() as db:
        found = await repo.find_session(db, "Default privacy")
    assert found.anonymous is True


async def test_a_session_can_be_created_identified_on_purpose(
    database, fake_bot, seeded, mentor_interaction
):
    await session_cog.session_create.callback(
        mentor_interaction,
        title="Named on purpose",
        module=str(seeded.module_id),
        cohort=str(seeded.cohort_id),
        mentor=str(seeded.mentor_id),
        end_time="2026-09-20 17:00",
        anonymous=False,
    )
    assert "identified" in text_of(mentor_interaction)
    async with database.session() as db:
        found = await repo.find_session(db, "Named on purpose")
    assert found.anonymous is False
