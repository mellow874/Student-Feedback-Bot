"""``/admin ...`` -- curriculum, roster and privacy administration."""

from __future__ import annotations

import io
from datetime import datetime

import discord
from discord import app_commands

from feedback_bot.bot.checks import is_admin
from feedback_bot.bot.common import (
    CommandError,
    bot_of,
    cohort_autocomplete,
    respond,
    session_autocomplete,
)
from feedback_bot.db import repositories as repo
from feedback_bot.exporting import build_csv, export_filename
from feedback_bot.logging_config import get_logger
from feedback_bot.validation import clean_title, parse_date

log = get_logger(__name__)

admin_group = app_commands.Group(
    name="admin",
    description="Academy administration",
    guild_only=True,
)
cohort_group = app_commands.Group(name="cohort", description="Manage cohorts", parent=admin_group)
module_group = app_commands.Group(name="module", description="Manage modules", parent=admin_group)
mentor_group = app_commands.Group(name="mentor", description="Manage mentors", parent=admin_group)


# --------------------------------------------------------------------------- #
# Cohorts
# --------------------------------------------------------------------------- #
@cohort_group.command(name="add", description="Create a cohort")
@app_commands.describe(
    name="Cohort name, e.g. 'Cohort 7'",
    start_date="Start date (YYYY-MM-DD)",
    end_date="End date (YYYY-MM-DD, optional)",
)
@app_commands.rename(start_date="start-date", end_date="end-date")
@is_admin()
async def cohort_add(
    interaction: discord.Interaction, name: str, start_date: str, end_date: str | None = None
) -> None:
    bot = bot_of(interaction)
    await interaction.response.defer(ephemeral=True, thinking=True)
    tz = bot.settings.tz
    clean = clean_title(name, field="Cohort name", limit=80)
    start = parse_date(start_date, tz).date()
    end = parse_date(end_date, tz).date() if end_date else None
    if end is not None and end < start:
        raise CommandError("The end date must not be before the start date.")

    async with bot.database.session() as db:
        try:
            cohort = await repo.create_cohort(db, name=clean, start_date=start, end_date=end)
        except repo.DuplicateRecordError as exc:
            raise CommandError(str(exc)) from exc
        cohort_id = cohort.id

    log.info("admin.cohort_added", cohort_id=cohort_id, name=clean, actor=interaction.user.id)
    await respond(interaction, f"Created cohort **{clean}** (#{cohort_id}), starting {start}.")


@cohort_group.command(name="list", description="List cohorts")
@is_admin()
async def cohort_list(interaction: discord.Interaction) -> None:
    bot = bot_of(interaction)
    await interaction.response.defer(ephemeral=True, thinking=True)
    async with bot.database.session() as db:
        rows = await repo.list_cohorts(db)
        counts = {row.id: await repo.count_active_students(db, cohort_id=row.id) for row in rows}
    if not rows:
        await respond(interaction, "No cohorts yet. Create one with `/admin cohort add`.")
        return
    lines = [
        f"**#{row.id} {row.name}** - {row.start_date}"
        + (f" to {row.end_date}" if row.end_date else "")
        + f" - {counts[row.id]} active student(s)"
        for row in rows
    ]
    await respond(interaction, "\n".join(lines)[:1900])


# --------------------------------------------------------------------------- #
# Modules
# --------------------------------------------------------------------------- #
@module_group.command(name="add", description="Create a module inside a cohort")
@app_commands.describe(name="Module name", cohort="Cohort the module belongs to")
@app_commands.autocomplete(cohort=cohort_autocomplete)
@is_admin()
async def module_add(interaction: discord.Interaction, name: str, cohort: str) -> None:
    bot = bot_of(interaction)
    await interaction.response.defer(ephemeral=True, thinking=True)
    clean = clean_title(name, field="Module name")

    async with bot.database.session() as db:
        cohort_row = await repo.find_cohort(db, cohort)
        if cohort_row is None:
            raise CommandError(f"No cohort matches `{cohort}`.")
        try:
            module = await repo.create_module(db, name=clean, cohort_id=cohort_row.id)
        except repo.DuplicateRecordError as exc:
            raise CommandError(str(exc)) from exc
        module_id = module.id
        cohort_name = cohort_row.name

    log.info("admin.module_added", module_id=module_id, name=clean, actor=interaction.user.id)
    await respond(interaction, f"Created module **{clean}** (#{module_id}) in **{cohort_name}**.")


@module_group.command(name="list", description="List modules")
@app_commands.describe(cohort="Only show modules in this cohort (optional)")
@app_commands.autocomplete(cohort=cohort_autocomplete)
@is_admin()
async def module_list(interaction: discord.Interaction, cohort: str | None = None) -> None:
    bot = bot_of(interaction)
    await interaction.response.defer(ephemeral=True, thinking=True)
    async with bot.database.session() as db:
        cohort_id: int | None = None
        if cohort:
            cohort_row = await repo.find_cohort(db, cohort)
            if cohort_row is None:
                raise CommandError(f"No cohort matches `{cohort}`.")
            cohort_id = cohort_row.id
        rows = await repo.list_modules(db, cohort_id=cohort_id)
        lines = [f"**#{row.id} {row.name}** - {row.cohort.name}" for row in rows]
    if not lines:
        await respond(interaction, "No modules yet. Create one with `/admin module add`.")
        return
    await respond(interaction, "\n".join(lines)[:1900])


# --------------------------------------------------------------------------- #
# Mentors
# --------------------------------------------------------------------------- #
@mentor_group.command(name="add", description="Register a mentor")
@app_commands.describe(user="Discord user", display_name="Name to show in reports (optional)")
@app_commands.rename(display_name="display-name")
@is_admin()
async def mentor_add(
    interaction: discord.Interaction, user: discord.User, display_name: str | None = None
) -> None:
    bot = bot_of(interaction)
    await interaction.response.defer(ephemeral=True, thinking=True)
    name = clean_title(display_name or user.display_name, field="Display name", limit=80)

    async with bot.database.session() as db:
        try:
            mentor = await repo.create_mentor(db, discord_user_id=user.id, display_name=name)
        except repo.DuplicateRecordError as exc:
            raise CommandError(str(exc)) from exc
        mentor_id = mentor.id

    log.info("admin.mentor_added", mentor_id=mentor_id, user_id=user.id, actor=interaction.user.id)
    await respond(interaction, f"Registered **{name}** ({user.mention}) as a mentor.")


@mentor_group.command(name="list", description="List mentors")
@is_admin()
async def mentor_list(interaction: discord.Interaction) -> None:
    bot = bot_of(interaction)
    await interaction.response.defer(ephemeral=True, thinking=True)
    async with bot.database.session() as db:
        rows = await repo.list_mentors(db)
    if not rows:
        await respond(interaction, "No mentors yet. Add one with `/admin mentor add`.")
        return
    lines = [f"**#{row.id} {row.display_name}** - <@{row.discord_user_id}>" for row in rows]
    await respond(interaction, "\n".join(lines)[:1900])


# --------------------------------------------------------------------------- #
# Roster
# --------------------------------------------------------------------------- #
@admin_group.command(name="enrol", description="Enrol a student into a cohort")
@app_commands.describe(user="Student to enrol", cohort="Cohort to enrol them into")
@app_commands.autocomplete(cohort=cohort_autocomplete)
@is_admin()
async def admin_enrol(interaction: discord.Interaction, user: discord.Member, cohort: str) -> None:
    bot = bot_of(interaction)
    await interaction.response.defer(ephemeral=True, thinking=True)

    async with bot.database.session() as db:
        cohort_row = await repo.find_cohort(db, cohort)
        if cohort_row is None:
            raise CommandError(f"No cohort matches `{cohort}`.")
        await repo.enrol_student(
            db,
            discord_user_id=user.id,
            cohort_id=cohort_row.id,
            display_name=user.display_name,
        )
        total = await repo.count_active_students(db, cohort_id=cohort_row.id)
        cohort_name = cohort_row.name

    log.info("admin.enrolled", user_id=user.id, cohort=cohort_name, actor=interaction.user.id)
    await respond(
        interaction,
        f"Enrolled {user.mention} in **{cohort_name}** ({total} active student(s)). "
        "Any earlier enrolment was deactivated.",
    )


@admin_group.command(name="unenrol", description="Remove a student from their cohort")
@app_commands.describe(user="Student to unenrol")
@is_admin()
async def admin_unenrol(interaction: discord.Interaction, user: discord.User) -> None:
    bot = bot_of(interaction)
    await interaction.response.defer(ephemeral=True, thinking=True)

    async with bot.database.session() as db:
        affected = await repo.unenrol_student(db, discord_user_id=user.id)

    if affected == 0:
        await respond(interaction, f"{user.mention} has no active enrolment.")
        return
    log.info("admin.unenrolled", user_id=user.id, actor=interaction.user.id)
    await respond(
        interaction,
        f"Unenrolled {user.mention}. Their past feedback is retained for historic reports.",
    )


# --------------------------------------------------------------------------- #
# Privacy and export
# --------------------------------------------------------------------------- #
@admin_group.command(
    name="privacy", description="Set a session's feedback to anonymous or identified"
)
@app_commands.describe(session="Session to change", mode="New privacy mode")
@app_commands.autocomplete(session=session_autocomplete)
@app_commands.choices(
    mode=[
        app_commands.Choice(name="anonymous", value="anonymous"),
        app_commands.Choice(name="identified", value="identified"),
    ]
)
@is_admin()
async def admin_privacy(
    interaction: discord.Interaction, session: str, mode: app_commands.Choice[str]
) -> None:
    bot = bot_of(interaction)
    await interaction.response.defer(ephemeral=True, thinking=True)

    async with bot.database.session() as db:
        training = await repo.find_session(db, session)
        if training is None:
            raise CommandError(f"No session matches `{session}`.")
        # Flipping this after the fact would either expose students who
        # answered anonymously, or discard identities already collected.
        if await repo.session_has_responses(db, session_id=training.id):
            raise CommandError(
                f"**{training.title}** already has responses, so its privacy mode is locked."
            )
        anonymous = mode.value == "anonymous"
        if training.anonymous == anonymous:
            raise CommandError(f"**{training.title}** is already {mode.value}.")
        training.anonymous = anonymous
        title = training.title
        session_id = training.id

    log.info(
        "admin.privacy_changed",
        session_id=session_id,
        anonymous=anonymous,
        actor=interaction.user.id,
    )
    await respond(interaction, f"**{title}** is now **{mode.value}**.")


@admin_group.command(name="export", description="Export a cohort's feedback as CSV")
@app_commands.describe(cohort="Cohort to export")
@app_commands.autocomplete(cohort=cohort_autocomplete)
@is_admin()
async def admin_export(interaction: discord.Interaction, cohort: str) -> None:
    bot = bot_of(interaction)
    await interaction.response.defer(ephemeral=True, thinking=True)

    async with bot.database.session() as db:
        cohort_row = await repo.find_cohort(db, cohort)
        if cohort_row is None:
            raise CommandError(f"No cohort matches `{cohort}`.")
        rows = await repo.export_rows_for_cohort(db, cohort_id=cohort_row.id)
        cohort_name = cohort_row.name

    if not rows:
        await respond(interaction, f"**{cohort_name}** has no feedback to export yet.")
        return

    csv_text = build_csv(rows)
    # utf-8-sig so Excel opens accented names correctly.
    payload = io.BytesIO(csv_text.encode("utf-8-sig"))
    filename = export_filename(cohort_name, datetime.now(bot.settings.tz))
    anonymous_rows = sum(1 for row in rows if row.anonymous)

    log.info(
        "admin.exported",
        cohort_id=cohort_row.id,
        rows=len(rows),
        actor=interaction.user.id,
    )
    await interaction.followup.send(
        content=(
            f"**{cohort_name}**: {len(rows)} response(s) exported."
            + (
                f" {anonymous_rows} row(s) are from anonymous sessions"
                " and carry no student identity."
                if anonymous_rows
                else ""
            )
        ),
        file=discord.File(payload, filename=filename),
        ephemeral=True,
    )
