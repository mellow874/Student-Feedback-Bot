"""Client wiring: intents, command registration and error rendering."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from zoneinfo import ZoneInfo

import discord
import pytest
from discord import app_commands

from feedback_bot.bot.checks import NotPermitted
from feedback_bot.bot.client import (
    GENERIC_ERROR,
    FeedbackBot,
    FeedbackCommandTree,
    build_intents,
)
from feedback_bot.bot.common import CommandError
from feedback_bot.db.engine import Database
from feedback_bot.services.feedback_service import AlreadySubmittedError
from feedback_bot.validation import ValidationError


@pytest.fixture
def settings() -> SimpleNamespace:
    return SimpleNamespace(
        guild_id=1,
        admin_role_id=111,
        mentor_role_id=222,
        mentors_channel_id=777,
        fallback_channel_id=777,
        timezone="Africa/Johannesburg",
        tz=ZoneInfo("Africa/Johannesburg"),
        feedback_window_hours=48,
        min_aggregate_count=3,
        scheduler_interval_seconds=60,
    )


@pytest.fixture
def bot(settings) -> FeedbackBot:
    return FeedbackBot(settings, MagicMock(spec=Database))


def test_only_the_required_intents_are_requested():
    intents = build_intents()
    assert intents.guilds and intents.members and intents.dm_messages
    # Privileged/unnecessary intents stay off.
    assert not intents.message_content
    assert not intents.presences


def test_bot_uses_the_error_handling_tree(bot):
    assert isinstance(bot.tree, FeedbackCommandTree)


def test_scheduler_runs_in_academy_time(bot, settings):
    assert str(bot.scheduler.scheduler.timezone) == settings.timezone


def make_interaction():
    interaction = MagicMock(spec=discord.Interaction)
    interaction.user = SimpleNamespace(id=42)
    interaction.command = None
    interaction.response = MagicMock()
    interaction.response.is_done.return_value = False
    interaction.response.send_message = AsyncMock()
    interaction.followup = MagicMock()
    interaction.followup.send = AsyncMock()
    return interaction


async def render_error(bot, error) -> str:
    interaction = make_interaction()
    await bot.tree.on_error(interaction, error)
    return interaction.response.send_message.await_args.args[0]


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (NotPermitted("You need the admin role to use this command."), "admin role"),
        (CommandError("No cohort matches `x`."), "No cohort matches"),
        (AlreadySubmittedError(), "already submitted"),
        (ValidationError("`12` is out of range."), "out of range"),
    ],
)
async def test_known_failures_are_explained_to_the_user(bot, error, expected):
    assert expected in await render_error(bot, error)


async def test_unknown_failures_are_not_leaked_to_the_user(bot):
    message = await render_error(bot, app_commands.AppCommandError("psycopg: connection refused"))
    assert message == GENERIC_ERROR


async def test_wrapped_errors_are_unwrapped(bot):
    """Command bodies raise inside CommandInvokeError; the cause is what matters."""
    wrapper = MagicMock(spec=app_commands.CommandInvokeError)
    wrapper.original = CommandError("No session matches `9`.")
    assert "No session matches" in await render_error(bot, wrapper)


async def test_errors_use_a_followup_once_the_response_is_done(bot):
    interaction = make_interaction()
    interaction.response.is_done.return_value = True
    await bot.tree.on_error(interaction, CommandError("nope"))
    interaction.response.send_message.assert_not_awaited()
    assert interaction.followup.send.await_args.kwargs["ephemeral"] is True
