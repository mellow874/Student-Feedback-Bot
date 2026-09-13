"""``/session create|end|close``."""

from __future__ import annotations

from collections.abc import Sequence

import discord
from discord import app_commands
from sqlalchemy.ext.asyncio import AsyncSession

from feedback_bot.bot.checks import is_mentor
from feedback_bot.bot.common import (
    CommandError,
    bot_of,
    cohort_autocomplete,
    ensure_owns,
    mentor_autocomplete,
    mentor_restriction,
    module_autocomplete,
    open_session_autocomplete,
    respond,
    respond_embed,
    session_autocomplete,
)
from feedback_bot.db import repositories as repo
from feedback_bot.db.models import Session, SessionStatus
from feedback_bot.logging_config import get_logger
from feedback_bot.services.session_service import close_feedback, open_feedback
from feedback_bot.validation import clean_title, parse_datetime

log = get_logger(__name__)

session_group = app_commands.Group(
    name="session",
    description="Create and run training sessions",
    guild_only=True,
)


async def _resolve_target(
    db: AsyncSession,
    interaction: discord.Interaction,
    reference: str | None,
    *,
    statuses: Sequence[SessionStatus],
    verb: str,
) -> Session:
    """Resolve an explicit session reference, or the caller's most recent one."""
    restriction = await mentor_restriction(interaction, db)
    if reference:
        training = await repo.find_session(db, reference)
        if training is None:
            raise CommandError(f"No session matches `{reference}`.")
        return ensure_owns(training, restriction)

    mentor = await repo.get_mentor_by_discord_id(db, interaction.user.id)
    if mentor is None:
        raise CommandError(
            "You aren't registered as a mentor, so there is no default session. "
            "Pass the `session` option, or ask an admin to run `/admin mentor add`."
        )
    training = await repo.latest_session_for_mentor(db, mentor_id=mentor.id, statuses=statuses)
    if training is None:
        wanted = " or ".join(status.value for status in statuses)
        raise CommandError(f"You have no {wanted} session to {verb}.")
    return training


@session_group.command(name="create", description="Schedule a session and its feedback window")
@app_commands.describe(
    title="Session title, e.g. 'Intro to async Python'",
    module="Module this session belongs to",
    cohort="Cohort attending",
    mentor="Mentor running the session",
    end_time="When the session ends (YYYY-MM-DD HH:MM, academy time)",
    anonymous="Collect feedback anonymously (defaults to the academy setting)",
)
@app_commands.rename(end_time="end-time")
@app_commands.autocomplete(
    module=module_autocomplete, cohort=cohort_autocomplete, mentor=mentor_autocomplete
)
@is_mentor()
async def session_create(
    interaction: discord.Interaction,
    title: str,
    module: str,
    cohort: str,
    mentor: str,
    end_time: str,
    anonymous: bool | None = None,
) -> None:
    bot = bot_of(interaction)
    await interaction.response.defer(ephemeral=True, thinking=True)

    # Unset means "use the academy default", which is anonymous.
    is_anonymous = bot.settings.default_anonymous if anonymous is None else anonymous

    clean = clean_title(title, field="Title")
    scheduled_end = parse_datetime(end_time, bot.settings.tz)

    async with bot.database.session() as db:
        cohort_row = await repo.find_cohort(db, cohort)
        if cohort_row is None:
            raise CommandError(f"No cohort matches `{cohort}`. Try `/admin cohort list`.")
        module_row = await repo.find_module(db, module, cohort_id=cohort_row.id)
        if module_row is None:
            raise CommandError(
                f"No module matches `{module}` in **{cohort_row.name}**. Try `/admin module list`."
            )
        mentor_row = await repo.find_mentor(db, mentor)
        if mentor_row is None:
            raise CommandError(f"No mentor matches `{mentor}`. Try `/admin mentor list`.")

        training = await repo.create_session(
            db,
            title=clean,
            module_id=module_row.id,
            mentor_id=mentor_row.id,
            cohort_id=cohort_row.id,
            scheduled_end=scheduled_end,
            anonymous=is_anonymous,
        )
        enrolled = await repo.count_active_students(db, cohort_id=cohort_row.id)
        session_id = training.id

    log.info(
        "session.created",
        session_id=session_id,
        title=clean,
        anonymous=is_anonymous,
        created_by=interaction.user.id,
    )
    await respond(
        interaction,
        f"Created session **#{session_id} - {clean}**\n"
        f"Module: **{module_row.name}** | Cohort: **{cohort_row.name}** "
        f"({enrolled} active student(s)) | Mentor: **{mentor_row.display_name}**\n"
        f"Ends {discord.utils.format_dt(scheduled_end, 'f')} "
        f"({discord.utils.format_dt(scheduled_end, 'R')}) - feedback opens automatically then"
        + (" - **anonymous**" if is_anonymous else " - **identified**")
        + f"\nFeedback closes {bot.settings.feedback_window_hours}h after opening.",
    )


@session_group.command(name="end", description="End a session now and ask students for feedback")
@app_commands.describe(session="Session to end (defaults to your most recent one)")
@app_commands.autocomplete(session=open_session_autocomplete)
@is_mentor()
async def session_end(interaction: discord.Interaction, session: str | None = None) -> None:
    bot = bot_of(interaction)
    await interaction.response.defer(ephemeral=True, thinking=True)

    async with bot.database.session() as db:
        training = await _resolve_target(
            db,
            interaction,
            session,
            statuses=(SessionStatus.OPEN, SessionStatus.SCHEDULED),
            verb="end",
        )
        session_id = training.id
        title = training.title

    opened, report = await open_feedback(bot, session_id)
    deadline = discord.utils.format_dt(opened.closes_at, "f") if opened.closes_at else "in 48 hours"
    await respond(
        interaction,
        f"**{title}** is now collecting feedback. {report.summary()}\n"
        f"The window closes {deadline}."
        + (
            "\nDelivery failures: "
            + ", ".join(f"<@{user_id}> ({reason})" for user_id, reason in report.failures)
            if report.failures
            else ""
        ),
    )


@session_group.command(name="close", description="Close a session's feedback window now")
@app_commands.describe(session="Session to close (defaults to your most recent open one)")
@app_commands.autocomplete(session=session_autocomplete)
@is_mentor()
async def session_close(interaction: discord.Interaction, session: str | None = None) -> None:
    bot = bot_of(interaction)
    await interaction.response.defer(ephemeral=True, thinking=True)

    async with bot.database.session() as db:
        training = await _resolve_target(
            db, interaction, session, statuses=(SessionStatus.OPEN,), verb="close"
        )
        session_id = training.id

    _, embed = await close_feedback(bot, session_id, post_report=False)
    await respond_embed(interaction, embed, ephemeral=True)
