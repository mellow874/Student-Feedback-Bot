"""Helpers shared by the command groups: resolution, autocomplete, replies."""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

import discord
from discord import app_commands
from sqlalchemy.ext.asyncio import AsyncSession

from feedback_bot.bot.checks import caller_role_ids
from feedback_bot.db import repositories as repo
from feedback_bot.db.models import Session, SessionStatus
from feedback_bot.logging_config import get_logger
from feedback_bot.permissions import has_admin
from feedback_bot.validation import WEEKDAY_NAMES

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


def is_admin_caller(interaction: discord.Interaction) -> bool:
    """Admins (and the guild owner) see the whole academy."""
    settings = bot_of(interaction).settings
    is_owner = interaction.guild is not None and interaction.guild.owner_id == interaction.user.id
    return has_admin(caller_role_ids(interaction), settings.admin_role_id, is_guild_owner=is_owner)


async def mentor_restriction(interaction: discord.Interaction, db: AsyncSession) -> int | None:
    """The mentor id a caller is limited to, or ``None`` for unrestricted.

    Mentors see only what they taught; admins see everything. A caller who is
    neither gets a clear message rather than an empty report.
    """
    if is_admin_caller(interaction):
        return None
    mentor = await repo.get_mentor_by_discord_id(db, interaction.user.id)
    if mentor is None:
        raise CommandError(
            "You aren't registered as a mentor, so there's nothing to show you. "
            "Ask an admin to run `/admin mentor add`."
        )
    return mentor.id


def ensure_owns(training: Session, mentor_id: int | None) -> Session:
    """Refuse access to another mentor's session."""
    if mentor_id is not None and training.mentor_id != mentor_id:
        raise CommandError(
            f"**{training.title}** belongs to another mentor, so you can't act on it."
        )
    return training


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
async def _autocomplete_restriction(
    interaction: discord.Interaction, db: AsyncSession
) -> int | None:
    """Like :func:`mentor_restriction`, but never raises inside a suggestion.

    An unregistered caller gets an empty list of suggestions rather than an
    error Discord has no way to display.
    """
    if is_admin_caller(interaction):
        return None
    mentor = await repo.get_mentor_by_discord_id(db, interaction.user.id)
    return mentor.id if mentor is not None else -1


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
        rows = await repo.search_sessions(
            db, current, mentor_id=await _autocomplete_restriction(interaction, db)
        )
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
            db,
            current,
            statuses=(SessionStatus.SCHEDULED, SessionStatus.OPEN),
            mentor_id=await _autocomplete_restriction(interaction, db),
        )
        return [
            app_commands.Choice(
                name=_clip(f"#{row.id} {row.title} [{row.status.value}]"), value=str(row.id)
            )
            for row in rows
        ]


async def schedule_autocomplete(
    interaction: discord.Interaction, current: str
) -> list[app_commands.Choice[str]]:
    """Timetabled classes, scoped to the caller's own unless they are an admin."""
    async with bot_of(interaction).database.session() as db:
        rows = await repo.search_recurring_classes(
            db, current, mentor_id=await _autocomplete_restriction(interaction, db)
        )
        return [
            app_commands.Choice(
                name=_clip(
                    f"#{row.id} {row.cohort.name} {row.title} "
                    f"{WEEKDAY_NAMES[row.weekday].capitalize()} {row.start_time:%H:%M}"
                ),
                value=str(row.id),
            )
            for row in rows
        ]
