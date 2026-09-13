"""Mentors see their own teaching; admins see the academy.

Two mentors, two cohorts, one database. Nothing a mentor runs may reveal the
other's feedback.
"""

from __future__ import annotations

from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest
from tests.conftest import make_settings

from feedback_bot.bot.cogs import feedback, nps, report
from feedback_bot.bot.cogs import session as session_cog
from feedback_bot.bot.common import CommandError
from feedback_bot.db import repositories as repo

MENTOR_A_DISCORD = 9001
MENTOR_B_DISCORD = 9002
ADMIN_DISCORD = 9003
ADMIN_ROLE = 111


@pytest.fixture
async def two_mentors(database, now):
    """Mentor A teaches cohort A, Mentor B teaches cohort B. Both have feedback."""
    async with database.session() as db:
        world = SimpleNamespace()
        for tag, discord_id in (("a", MENTOR_A_DISCORD), ("b", MENTOR_B_DISCORD)):
            cohort = await repo.create_cohort(db, name=f"2026-{tag}-jan", start_date=now.date())
            module = await repo.create_module(db, name=f"{tag} module", cohort_id=cohort.id)
            mentor = await repo.create_mentor(
                db, discord_user_id=discord_id, display_name=f"Mentor {tag.upper()}"
            )
            await repo.enrol_student(
                db, discord_user_id=discord_id + 100, cohort_id=cohort.id, display_name="Student"
            )
            training = await repo.create_session(
                db,
                title=f"{tag} class",
                module_id=module.id,
                mentor_id=mentor.id,
                cohort_id=cohort.id,
                scheduled_end=now - timedelta(minutes=5),
            )
            repo.mark_open(training, now=now, window_hours=48)
            await repo.insert_response(
                db,
                session_id=training.id,
                student_id=None,
                student_hash=f"hash-{tag}",
                rating=10 if tag == "a" else 0,
                comment=f"{tag} comment",
            )
            setattr(
                world,
                tag,
                SimpleNamespace(
                    cohort_id=cohort.id,
                    module_id=module.id,
                    mentor_id=mentor.id,
                    session_id=training.id,
                    discord_id=discord_id,
                ),
            )
        return world


def interaction_for(bot, discord_id: int, *, admin: bool = False):
    """A deferred interaction from a mentor, or from an admin."""
    if admin:
        user = MagicMock(spec=discord.Member)
        user.roles = [SimpleNamespace(id=ADMIN_ROLE)]
    else:
        user = MagicMock(spec=discord.Member)
        user.roles = []
    user.id = discord_id
    user.display_name = "Someone"
    user.mention = f"<@{discord_id}>"

    interaction = MagicMock(spec=discord.Interaction)
    interaction.client = bot
    interaction.user = user
    interaction.guild = SimpleNamespace(owner_id=0)
    interaction.response = MagicMock()
    interaction.response.defer = AsyncMock()
    interaction.response.is_done.return_value = True
    interaction.followup = MagicMock()
    interaction.followup.send = AsyncMock()
    return interaction


def text_of(interaction) -> str:
    call = interaction.followup.send.await_args
    return call.args[0] if call.args else call.kwargs.get("content", "")


def embed_of(interaction):
    return interaction.followup.send.await_args.kwargs["embed"]


def fields_of(interaction) -> dict[str, str]:
    return {field.name: field.value for field in embed_of(interaction).fields}


@pytest.fixture
def scoping_bot(database):
    from tests.conftest import make_fake_bot

    return make_fake_bot(database, make_settings(admin_role_id=ADMIN_ROLE))


async def test_a_mentor_cannot_open_another_mentors_session(scoping_bot, two_mentors):
    interaction = interaction_for(scoping_bot, MENTOR_A_DISCORD)
    with pytest.raises(CommandError, match="belongs to another mentor"):
        await session_cog.session_end.callback(interaction, session=str(two_mentors.b.session_id))


async def test_a_mentor_cannot_close_another_mentors_session(scoping_bot, two_mentors):
    interaction = interaction_for(scoping_bot, MENTOR_A_DISCORD)
    with pytest.raises(CommandError, match="belongs to another mentor"):
        await session_cog.session_close.callback(interaction, session=str(two_mentors.b.session_id))


async def test_a_mentor_cannot_read_another_mentors_responses(scoping_bot, two_mentors):
    interaction = interaction_for(scoping_bot, MENTOR_A_DISCORD)
    with pytest.raises(CommandError, match="belongs to another mentor"):
        await feedback.feedback_recent.callback(interaction, session=str(two_mentors.b.session_id))


async def test_a_mentor_cannot_score_another_mentors_session(scoping_bot, two_mentors):
    interaction = interaction_for(scoping_bot, MENTOR_A_DISCORD)
    with pytest.raises(CommandError, match="belongs to another mentor"):
        await nps.nps_session.callback(interaction, session=str(two_mentors.b.session_id))


async def test_a_mentor_cannot_report_on_another_mentors_session(scoping_bot, two_mentors):
    interaction = interaction_for(scoping_bot, MENTOR_A_DISCORD)
    with pytest.raises(CommandError, match="belongs to another mentor"):
        await report.report_session.callback(interaction, session=str(two_mentors.b.session_id))
    assert scoping_bot.channel_messages == []


async def test_a_mentor_cannot_look_up_another_mentors_nps(scoping_bot, two_mentors):
    interaction = interaction_for(scoping_bot, MENTOR_A_DISCORD)
    with pytest.raises(CommandError, match="only view your own NPS"):
        await nps.nps_mentor.callback(interaction, mentor=str(two_mentors.b.mentor_id))


async def test_a_mentor_sees_their_own_work_normally(scoping_bot, two_mentors):
    interaction = interaction_for(scoping_bot, MENTOR_A_DISCORD)
    await nps.nps_session.callback(interaction, session=str(two_mentors.a.session_id))
    assert fields_of(interaction)["NPS"] == "**+100.0**"


async def test_cohort_scores_only_count_the_callers_own_sessions(scoping_bot, two_mentors):
    """Mentor A querying Mentor B's cohort sees nothing, not B's numbers."""
    interaction = interaction_for(scoping_bot, MENTOR_A_DISCORD)
    await nps.nps_cohort.callback(interaction, cohort=str(two_mentors.b.cohort_id))
    fields = fields_of(interaction)
    assert fields["NPS"] == "**n/a**"
    assert fields["Responses"] == "0"


async def test_module_scores_are_scoped_the_same_way(scoping_bot, two_mentors):
    interaction = interaction_for(scoping_bot, MENTOR_A_DISCORD)
    await nps.nps_module.callback(interaction, module=str(two_mentors.b.module_id))
    assert fields_of(interaction)["Responses"] == "0"


async def test_range_scores_are_scoped_the_same_way(scoping_bot, two_mentors, now):
    interaction = interaction_for(scoping_bot, MENTOR_A_DISCORD)
    day = now.strftime("%Y-%m-%d")
    await nps.nps_range.callback(interaction, start=day, end=day)
    # Only Mentor A's single response, not both.
    assert fields_of(interaction)["Responses"] == "1"
    assert fields_of(interaction)["NPS"] == "**+100.0**"


async def test_an_admin_sees_everything(scoping_bot, two_mentors, now):
    admin = interaction_for(scoping_bot, ADMIN_DISCORD, admin=True)
    await nps.nps_session.callback(admin, session=str(two_mentors.b.session_id))
    assert fields_of(admin)["NPS"] == "**-100.0**"

    across = interaction_for(scoping_bot, ADMIN_DISCORD, admin=True)
    day = now.strftime("%Y-%m-%d")
    await nps.nps_range.callback(across, start=day, end=day)
    # Both mentors' responses: one 10 and one 0.
    assert fields_of(across)["Responses"] == "2"
    assert fields_of(across)["NPS"] == "**+0.0**"


async def test_an_admin_can_act_on_any_session(scoping_bot, two_mentors):
    admin = interaction_for(scoping_bot, ADMIN_DISCORD, admin=True)
    await session_cog.session_close.callback(admin, session=str(two_mentors.b.session_id))
    assert "Feedback closed" in embed_of(admin).title


async def test_someone_who_is_neither_gets_a_clear_message(scoping_bot, two_mentors):
    stranger = interaction_for(scoping_bot, 4242)
    with pytest.raises(CommandError, match="aren't registered as a mentor"):
        await nps.nps_session.callback(stranger, session=str(two_mentors.a.session_id))
