"""Helpers shared by the command groups: resolution, autocomplete, replies."""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

import discord
from discord import app_commands

from feedback_bot.db import repositories as repo
from feedback_bot.db.models import SessionStatus
from feedback_bot.logging_config import get_logger

if TYPE_CHECKING:
    from feedback_bot.bot.client import FeedbackBot

log = get_logger(__name__)

CHOICE_NAME_LIMIT = 100


class CommandError(RuntimeError):
    """A user-facing failure inside a command body."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


def bot_of(interaction: discord.Interaction) -> FeedbackBot:
    return cast("FeedbackBot", interaction.client)


def _clip(text: str) -> str:
    return text if len(text) <= CHOICE_NAME_LIMIT else text[: CHOICE_NAME_LIMIT - 1] + "\u2026"


async def respond(
    interaction: discord.Interaction, content: str, *, ephemeral: bool = True
) -> None:
    """Reply once, whether or not the interaction was already deferred."""
    if interaction.response.is_done():
        await interaction.followup.send(content, ephemeral=ephemeral)
    else:
        await interaction.response.send_message(content, ephemeral=ephemeral)


async def respond_embed(
    interaction: discord.Interaction,
    embed: discord.Embed,
    *,
    ephemeral: bool = True,
    file: discord.File | None = None,
) -> None:
    if interaction.response.is_done():
        if file is not None:
            await interaction.followup.send(embed=embed, file=file, ephemeral=ephemeral)
        else:
            await interaction.followup.send(embed=embed, ephemeral=ephemeral)
    elif file is not None:
        await interaction.response.send_message(embed=embed, file=file, ephemeral=ephemeral)
    else:
        await interaction.response.send_message(embed=embed, ephemeral=ephemeral)


# --------------------------------------------------------------------------- #
# Autocomplete
# --------------------------------------------------------------------------- #
async def cohort_autocomplete(
    interaction: discord.Interaction, current: str
) -> list[app_commands.Choice[str]]:
    async with bot_of(interaction).database.session() as db:
        rows = await repo.search_cohorts(db, current)
        return [
            app_commands.Choice(name=_clip(f"{row.name} (#{row.id})"), value=str(row.id))
            for row in rows
        ]


async def module_autocomplete(
    interaction: discord.Interaction, current: str
) -> list[app_commands.Choice[str]]:
    async with bot_of(interaction).database.session() as db:
        rows = await repo.search_modules(db, current)
        return [
            app_commands.Choice(name=_clip(f"{row.name} - {row.cohort.name}"), value=str(row.id))
            for row in rows
        ]


async def mentor_autocomplete(
    interaction: discord.Interaction, current: str
) -> list[app_commands.Choice[str]]:
    async with bot_of(interaction).database.session() as db:
        rows = await repo.search_mentors(db, current)
        return [
            app_commands.Choice(name=_clip(row.display_name), value=str(row.id)) for row in rows
        ]


async def session_autocomplete(
    interaction: discord.Interaction, current: str
) -> list[app_commands.Choice[str]]:
    async with bot_of(interaction).database.session() as db:
        rows = await repo.search_sessions(db, current)
        return [
            app_commands.Choice(
                name=_clip(f"#{row.id} {row.title} [{row.status.value}]"), value=str(row.id)
            )
            for row in rows
        ]


async def open_session_autocomplete(
    interaction: discord.Interaction, current: str
) -> list[app_commands.Choice[str]]:
    """Only sessions that can still be opened or closed."""
    async with bot_of(interaction).database.session() as db:
        rows = await repo.search_sessions(
            db, current, statuses=(SessionStatus.SCHEDULED, SessionStatus.OPEN)
        )
        return [
            app_commands.Choice(
                name=_clip(f"#{row.id} {row.title} [{row.status.value}]"), value=str(row.id)
            )
            for row in rows
        ]
