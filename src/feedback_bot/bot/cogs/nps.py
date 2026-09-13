"""``/nps session|cohort|module|mentor|range``.

Every subcommand resolves a scope, then hands it to the same summary pipeline,
so the numbers are identical no matter how you slice them.
"""

from __future__ import annotations

import discord
from discord import app_commands

from feedback_bot.bot.checks import is_mentor
from feedback_bot.bot.common import (
    CommandError,
    bot_of,
    cohort_autocomplete,
    ensure_owns,
    mentor_autocomplete,
    mentor_restriction,
    module_autocomplete,
    respond_embed,
    session_autocomplete,
)
from feedback_bot.bot.embeds import summary_embed
from feedback_bot.db import repositories as repo
from feedback_bot.services.reporting import summarise_scope
from feedback_bot.validation import ValidationError, parse_date

nps_group = app_commands.Group(
    name="nps",
    description="Net Promoter Score, computed live",
    guild_only=True,
)


async def _reply_with_scope(interaction: discord.Interaction, scope: repo.Scope) -> None:
    bot = bot_of(interaction)
    async with bot.database.session() as db:
        summary = await summarise_scope(
            db, scope, min_aggregate_count=bot.settings.min_aggregate_count
        )
        sessions_counted = await repo.count_sessions_in_scope(db, scope)
    await respond_embed(
        interaction,
        summary_embed(summary, sessions_counted=sessions_counted),
        ephemeral=True,
    )


@nps_group.command(name="session", description="NPS for one session")
@app_commands.describe(session="Session to score")
@app_commands.autocomplete(session=session_autocomplete)
@is_mentor()
async def nps_session(interaction: discord.Interaction, session: str) -> None:
    bot = bot_of(interaction)
    await interaction.response.defer(ephemeral=True, thinking=True)
    async with bot.database.session() as db:
        training = await repo.find_session(db, session)
        if training is None:
            raise CommandError(f"No session matches `{session}`.")
        ensure_owns(training, await mentor_restriction(interaction, db))
        scope = repo.scope_session(training)
    await _reply_with_scope(interaction, scope)


@nps_group.command(name="cohort", description="NPS across every session of a cohort")
@app_commands.describe(cohort="Cohort to score")
@app_commands.autocomplete(cohort=cohort_autocomplete)
@is_mentor()
async def nps_cohort(interaction: discord.Interaction, cohort: str) -> None:
    bot = bot_of(interaction)
    await interaction.response.defer(ephemeral=True, thinking=True)
    async with bot.database.session() as db:
        row = await repo.find_cohort(db, cohort)
        if row is None:
            raise CommandError(f"No cohort matches `{cohort}`.")
        scope = repo.scope_cohort(row, mentor_id=await mentor_restriction(interaction, db))
    await _reply_with_scope(interaction, scope)


@nps_group.command(name="module", description="NPS across every session of a module")
@app_commands.describe(module="Module to score")
@app_commands.autocomplete(module=module_autocomplete)
@is_mentor()
async def nps_module(interaction: discord.Interaction, module: str) -> None:
    bot = bot_of(interaction)
    await interaction.response.defer(ephemeral=True, thinking=True)
    async with bot.database.session() as db:
        row = await repo.find_module(db, module)
        if row is None:
            raise CommandError(f"No module matches `{module}`.")
        scope = repo.scope_module(row, mentor_id=await mentor_restriction(interaction, db))
    await _reply_with_scope(interaction, scope)


@nps_group.command(name="mentor", description="NPS across every session a mentor ran")
@app_commands.describe(mentor="Mentor to score")
@app_commands.autocomplete(mentor=mentor_autocomplete)
@is_mentor()
async def nps_mentor(interaction: discord.Interaction, mentor: str) -> None:
    bot = bot_of(interaction)
    await interaction.response.defer(ephemeral=True, thinking=True)
    async with bot.database.session() as db:
        row = await repo.find_mentor(db, mentor)
        if row is None:
            raise CommandError(f"No mentor matches `{mentor}`.")
        restriction = await mentor_restriction(interaction, db)
        if restriction is not None and row.id != restriction:
            raise CommandError(f"You can only view your own NPS, not **{row.display_name}**'s.")
        scope = repo.scope_mentor(row)
    await _reply_with_scope(interaction, scope)


@nps_group.command(name="range", description="NPS for sessions that ended in a date range")
@app_commands.describe(start="From date (YYYY-MM-DD)", end="To date (YYYY-MM-DD, inclusive)")
@app_commands.rename(start="from", end="to")
@is_mentor()
async def nps_range(interaction: discord.Interaction, start: str, end: str) -> None:
    bot = bot_of(interaction)
    await interaction.response.defer(ephemeral=True, thinking=True)
    tz = bot.settings.tz
    start_at = parse_date(start, tz)
    end_at = parse_date(end, tz)
    if end_at < start_at:
        raise ValidationError("The `to` date must not be before the `from` date.")
    # A bare date means "the whole of that day".
    if end_at.hour == 0 and end_at.minute == 0 and end_at.second == 0:
        end_at = end_at.replace(hour=23, minute=59, second=59)
    async with bot.database.session() as db:
        restriction = await mentor_restriction(interaction, db)
    await _reply_with_scope(interaction, repo.scope_range(start_at, end_at, mentor_id=restriction))
