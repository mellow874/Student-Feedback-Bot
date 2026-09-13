"""``/schedule add|list|remove`` -- the weekly timetable.

Set a class up once ("2026-cs-jan, Mondays and Thursdays at 10:00") and the
scheduler creates each week's session on its own. Nobody runs
``/session create`` every Monday.
"""

from __future__ import annotations

import discord
from discord import app_commands

from feedback_bot.bot.checks import is_admin, is_mentor
from feedback_bot.bot.common import (
    CommandError,
    bot_of,
    cohort_autocomplete,
    mentor_autocomplete,
    mentor_restriction,
    module_autocomplete,
    respond,
    schedule_autocomplete,
)
from feedback_bot.db import repositories as repo
from feedback_bot.logging_config import get_logger
from feedback_bot.scheduling import ClassSlot, next_occurrence_end
from feedback_bot.validation import (
    clean_title,
    format_weekdays,
    parse_duration_minutes,
    parse_time_of_day,
    parse_weekdays,
)

log = get_logger(__name__)

DEFAULT_DURATION_MINUTES = 60

schedule_group = app_commands.Group(
    name="schedule",
    description="Weekly class timetable",
    guild_only=True,
)


@schedule_group.command(name="add", description="Timetable a weekly class")
@app_commands.describe(
    cohort="Cohort attending",
    module="Module being taught",
    mentor="Mentor running the class",
    days="Days of the week, e.g. mon,tue,thu",
    start_time="Local start time, 24-hour, e.g. 10:00",
    duration="Class length in minutes (default 60)",
    title="Session title (defaults to the module name)",
    anonymous="Collect this class's feedback anonymously (defaults to the academy setting)",
)
@app_commands.rename(start_time="start-time")
@app_commands.autocomplete(
    cohort=cohort_autocomplete, module=module_autocomplete, mentor=mentor_autocomplete
)
@is_admin()
async def schedule_add(
    interaction: discord.Interaction,
    cohort: str,
    module: str,
    mentor: str,
    days: str,
    start_time: str,
    duration: app_commands.Range[int, 1, 720] = DEFAULT_DURATION_MINUTES,
    title: str | None = None,
    anonymous: bool | None = None,
) -> None:
    bot = bot_of(interaction)
    await interaction.response.defer(ephemeral=True, thinking=True)

    is_anonymous = bot.settings.default_anonymous if anonymous is None else anonymous

    weekdays = parse_weekdays(days)
    at = parse_time_of_day(start_time)
    minutes = parse_duration_minutes(duration)

    async with bot.database.session() as db:
        cohort_row = await repo.find_cohort(db, cohort)
        if cohort_row is None:
            raise CommandError(f"No cohort matches `{cohort}`.")
        module_row = await repo.find_module(db, module, cohort_id=cohort_row.id)
        if module_row is None:
            raise CommandError(
                f"No module matches `{module}` in **{cohort_row.name}**. "
                "Add it with `/admin module add` first."
            )
        mentor_row = await repo.find_mentor(db, mentor)
        if mentor_row is None:
            raise CommandError(f"No mentor matches `{mentor}`.")
        # Read everything needed for the reply now: a duplicate below forces a
        # rollback, after which these objects can no longer be read.
        cohort_id, cohort_name = cohort_row.id, cohort_row.name
        module_id, module_name = module_row.id, module_row.name
        mentor_id, mentor_name = mentor_row.id, mentor_row.display_name

    base_title = clean_title(title or module_name, field="Title")
    created: list[int] = []
    skipped: list[int] = []
    # One transaction per day: a rollback must not discard the days that worked.
    for weekday in weekdays:
        async with bot.database.session() as db:
            try:
                rule = await repo.create_recurring_class(
                    db,
                    title=base_title,
                    cohort_id=cohort_id,
                    module_id=module_id,
                    mentor_id=mentor_id,
                    weekday=weekday,
                    start_time=at,
                    duration_minutes=minutes,
                    anonymous=is_anonymous,
                )
            except repo.DuplicateRecordError:
                skipped.append(weekday)
                continue
            rule_id = rule.id
        created.append(weekday)
        log.info(
            "schedule.added",
            rule_id=rule_id,
            cohort_id=cohort_id,
            weekday=weekday,
            start_time=str(at),
            actor=interaction.user.id,
        )

    if not created:
        raise CommandError(
            f"**{cohort_name}** already has **{module_name}** timetabled on "
            f"{format_weekdays(skipped)} at {at:%H:%M}."
        )

    slot = ClassSlot(weekday=created[0], start_time=at, duration_minutes=minutes)
    next_end = next_occurrence_end(slot, bot.settings.tz, after=discord.utils.utcnow())
    message = (
        f"Timetabled **{base_title}** for **{cohort_name}**\n"
        f"Module: **{module_name}** | Mentor: **{mentor_name}**\n"
        f"{format_weekdays(created)} at **{at:%H:%M}** for {minutes} minutes"
        + (" | **anonymous**" if is_anonymous else " | **identified**")
        + f"\nFirst feedback window opens {discord.utils.format_dt(next_end, 'R')} "
        f"({discord.utils.format_dt(next_end, 'f')}) - automatically."
    )
    if skipped:
        message += f"\n_Already timetabled on {format_weekdays(skipped)}; left alone._"
    await respond(interaction, message)


@schedule_group.command(name="list", description="Show the weekly timetable")
@app_commands.describe(cohort="Only show this cohort (optional)")
@app_commands.autocomplete(cohort=cohort_autocomplete)
@is_mentor()
async def schedule_list(interaction: discord.Interaction, cohort: str | None = None) -> None:
    bot = bot_of(interaction)
    await interaction.response.defer(ephemeral=True, thinking=True)

    async with bot.database.session() as db:
        restriction = await mentor_restriction(interaction, db)
        cohort_id: int | None = None
        if cohort:
            cohort_row = await repo.find_cohort(db, cohort)
            if cohort_row is None:
                raise CommandError(f"No cohort matches `{cohort}`.")
            cohort_id = cohort_row.id
        rules = await repo.list_recurring_classes(db, cohort_id=cohort_id, mentor_id=restriction)
        lines = [
            f"**#{rule.id}** {rule.cohort.name} - {rule.title} "
            f"({rule.module.name}, {rule.mentor.display_name})\n"
            f"  {format_weekdays([rule.weekday])} at {rule.start_time:%H:%M} "
            f"for {rule.duration_minutes}min" + (" - anonymous" if rule.anonymous else "")
            for rule in rules
        ]

    if not lines:
        await respond(
            interaction,
            "Nothing timetabled yet."
            + ("" if restriction is None else " (Showing only your own classes.)"),
        )
        return
    header = f"**Timetable** ({len(lines)} class(es), times in {bot.settings.timezone})\n"
    await respond(interaction, (header + "\n".join(lines))[:1900])


@schedule_group.command(name="remove", description="Stop a weekly class from being scheduled")
@app_commands.describe(schedule="Timetabled class to remove")
@app_commands.autocomplete(schedule=schedule_autocomplete)
@is_admin()
async def schedule_remove(interaction: discord.Interaction, schedule: str) -> None:
    bot = bot_of(interaction)
    await interaction.response.defer(ephemeral=True, thinking=True)

    if not schedule.isdigit():
        raise CommandError("Pick a timetabled class from the list.")

    async with bot.database.session() as db:
        rule = await repo.get_recurring_class(db, int(schedule))
        if rule is None:
            raise CommandError(f"No timetabled class matches `{schedule}`.")
        removed = await repo.deactivate_recurring_class(db, rule_id=rule.id)
        label = f"{rule.title} ({rule.cohort.name}, {format_weekdays([rule.weekday])})"

    if not removed:
        raise CommandError(f"**{label}** was already removed.")
    log.info("schedule.removed", rule_id=int(schedule), actor=interaction.user.id)
    await respond(
        interaction,
        f"Removed **{label}** from the timetable. "
        "Sessions already created are untouched - close them with `/session close` if needed.",
    )
