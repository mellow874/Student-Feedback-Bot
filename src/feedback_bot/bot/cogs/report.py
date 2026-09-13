"""``/report session`` -- posts a summary embed to the mentors channel."""

from __future__ import annotations

import discord
from discord import app_commands

from feedback_bot.bot.checks import is_mentor
from feedback_bot.bot.common import (
    CommandError,
    bot_of,
    ensure_owns,
    mentor_restriction,
    respond,
    respond_embed,
    session_autocomplete,
)
from feedback_bot.bot.embeds import summary_embed
from feedback_bot.db import repositories as repo
from feedback_bot.services.reporting import summarise_session
from feedback_bot.services.session_service import publish_report

report_group = app_commands.Group(
    name="report",
    description="Publish feedback summaries",
    guild_only=True,
)


@report_group.command(name="session", description="Post a session summary to the mentors channel")
@app_commands.describe(session="Session to report on")
@app_commands.autocomplete(session=session_autocomplete)
@is_mentor()
async def report_session(interaction: discord.Interaction, session: str) -> None:
    bot = bot_of(interaction)
    await interaction.response.defer(ephemeral=True, thinking=True)

    async with bot.database.session() as db:
        training = await repo.find_session(db, session)
        if training is None:
            raise CommandError(f"No session matches `{session}`.")
        ensure_owns(training, await mentor_restriction(interaction, db))
        summary = await summarise_session(
            db, training, min_aggregate_count=bot.settings.min_aggregate_count
        )
        session_id = training.id
        title = training.title

    embed = summary_embed(summary, title=f"Feedback report - {title}")
    message = await publish_report(bot, embed, session_id=session_id)
    if message is None:
        # Nowhere to post it: hand the mentor the embed directly rather than
        # losing the report.
        await respond_embed(interaction, embed, ephemeral=True)
        await respond(
            interaction,
            "MENTORS_CHANNEL_ID isn't configured (or I can't post there), "
            "so the report is above instead.",
        )
        return
    await respond(interaction, f"Report posted: {message.jump_url}")
