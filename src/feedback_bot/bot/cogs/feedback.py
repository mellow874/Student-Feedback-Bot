"""``/feedback recent``."""

from __future__ import annotations

import discord
from discord import app_commands

from feedback_bot.bot.checks import is_mentor
from feedback_bot.bot.common import (
    CommandError,
    bot_of,
    ensure_owns,
    mentor_restriction,
    respond_embed,
    session_autocomplete,
)
from feedback_bot.bot.embeds import recent_responses_embed
from feedback_bot.db import repositories as repo
from feedback_bot.db.models import SessionStatus

RECENT_LIMIT = 10

feedback_group = app_commands.Group(
    name="feedback",
    description="Inspect collected feedback",
    guild_only=True,
)


@feedback_group.command(name="recent", description="Show the latest responses for a session")
@app_commands.describe(
    session="Session to inspect (defaults to your most recent one)",
    limit="How many responses to show (1-25, default 10)",
)
@app_commands.autocomplete(session=session_autocomplete)
@is_mentor()
async def feedback_recent(
    interaction: discord.Interaction,
    session: str | None = None,
    limit: app_commands.Range[int, 1, 25] = RECENT_LIMIT,
) -> None:
    bot = bot_of(interaction)
    await interaction.response.defer(ephemeral=True, thinking=True)

    async with bot.database.session() as db:
        restriction = await mentor_restriction(interaction, db)
        if session:
            training = await repo.find_session(db, session)
            if training is None:
                raise CommandError(f"No session matches `{session}`.")
            ensure_owns(training, restriction)
        else:
            mentor = await repo.get_mentor_by_discord_id(db, interaction.user.id)
            if mentor is None:
                raise CommandError("You aren't registered as a mentor; pass the `session` option.")
            training = await repo.latest_session_for_mentor(
                db,
                mentor_id=mentor.id,
                statuses=(SessionStatus.OPEN, SessionStatus.CLOSED, SessionStatus.SCHEDULED),
            )
            if training is None:
                raise CommandError("You have no sessions yet.")

        rows = await repo.recent_responses(db, repo.scope_session(training), limit=limit)
        label = f"#{training.id} {training.title}"

    await respond_embed(interaction, recent_responses_embed(rows, label=label), ephemeral=True)
