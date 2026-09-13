"""``/schedule add|list|remove``."""

from __future__ import annotations

import pytest
from tests.test_commands import embed_of, make_interaction, text_of  # noqa: F401

from feedback_bot.bot.cogs import schedule
from feedback_bot.bot.common import CommandError
from feedback_bot.db import repositories as repo
from feedback_bot.validation import ValidationError


@pytest.fixture
def admin_interaction(fake_bot):
    return make_interaction(fake_bot)


async def add(interaction, seeded, **overrides):
    options = {
        "cohort": str(seeded.cohort_id),
        "module": str(seeded.module_id),
        "mentor": str(seeded.mentor_id),
        "days": "mon,tue,thu",
        "start_time": "10:00",
    }
    options.update(overrides)
    await schedule.schedule_add.callback(interaction, **options)


async def test_adding_a_class_creates_one_rule_per_day(database, seeded, admin_interaction):
    await add(admin_interaction, seeded)
    message = text_of(admin_interaction)
    assert "Mon, Tue, Thu at **10:00**" in message
    assert "60 minutes" in message
    assert "automatically" in message

    async with database.session() as db:
        rules = await repo.list_recurring_classes(db)
    assert [rule.weekday for rule in rules] == [0, 1, 3]
    assert all(rule.duration_minutes == 60 for rule in rules)
    assert all(rule.title == "Async Python" for rule in rules)  # defaults to the module


async def test_a_custom_title_and_duration_are_kept(database, seeded, admin_interaction):
    await add(admin_interaction, seeded, days="wed", title="Lab session", duration=90)
    async with database.session() as db:
        [rule] = await repo.list_recurring_classes(db)
    assert (rule.title, rule.weekday, rule.duration_minutes) == ("Lab session", 2, 90)


async def test_an_anonymous_class_is_recorded_as_such(database, seeded, admin_interaction):
    await add(admin_interaction, seeded, days="fri", anonymous=True)
    async with database.session() as db:
        [rule] = await repo.list_recurring_classes(db)
    assert rule.anonymous is True
    assert "anonymous" in text_of(admin_interaction)


async def test_adding_the_same_slot_twice_is_refused(database, seeded, fake_bot):
    await add(make_interaction(fake_bot), seeded, days="mon")
    with pytest.raises(CommandError, match="already has"):
        await add(make_interaction(fake_bot), seeded, days="mon")


async def test_partially_overlapping_days_add_only_the_new_ones(database, seeded, fake_bot):
    await add(make_interaction(fake_bot), seeded, days="mon")
    second = make_interaction(fake_bot)
    await add(second, seeded, days="mon,tue")
    assert "Already timetabled on Mon" in text_of(second)

    async with database.session() as db:
        rules = await repo.list_recurring_classes(db)
    assert [rule.weekday for rule in rules] == [0, 1]


@pytest.mark.parametrize("days", ["", "funday", "mon,notaday"])
async def test_invalid_days_are_rejected(seeded, fake_bot, days):
    with pytest.raises(ValidationError):
        await add(make_interaction(fake_bot), seeded, days=days)


@pytest.mark.parametrize("start", ["25:00", "half past ten", ""])
async def test_invalid_times_are_rejected(seeded, fake_bot, start):
    with pytest.raises(ValidationError):
        await add(make_interaction(fake_bot), seeded, start_time=start)


async def test_an_unknown_cohort_is_reported(seeded, fake_bot):
    with pytest.raises(CommandError, match="No cohort matches"):
        await add(make_interaction(fake_bot), seeded, cohort="nope")


async def test_listing_shows_the_timetable(database, seeded, fake_bot):
    await add(make_interaction(fake_bot), seeded, days="mon,thu")
    listing = make_interaction(fake_bot)
    await schedule.schedule_list.callback(listing)
    message = text_of(listing)
    assert "2 class(es)" in message
    assert "Cohort 7" in message
    assert "Mon at 10:00" in message
    assert "Thu at 10:00" in message


async def test_listing_an_empty_timetable_says_so(fake_bot, seeded):
    listing = make_interaction(fake_bot)
    await schedule.schedule_list.callback(listing)
    assert "Nothing timetabled yet" in text_of(listing)


async def test_removing_a_class_stops_it_being_listed(database, seeded, fake_bot):
    await add(make_interaction(fake_bot), seeded, days="mon")
    async with database.session() as db:
        [rule] = await repo.list_recurring_classes(db)

    removal = make_interaction(fake_bot)
    await schedule.schedule_remove.callback(removal, schedule=str(rule.id))
    assert "Removed" in text_of(removal)

    async with database.session() as db:
        assert await repo.list_recurring_classes(db) == []

    with pytest.raises(CommandError, match="already removed"):
        await schedule.schedule_remove.callback(make_interaction(fake_bot), schedule=str(rule.id))


async def test_removing_something_that_does_not_exist(fake_bot, seeded):
    with pytest.raises(CommandError, match="No timetabled class matches"):
        await schedule.schedule_remove.callback(make_interaction(fake_bot), schedule="4242")


async def test_classes_are_anonymous_by_default(database, seeded, fake_bot):
    """Melsoft's policy: mentors never see who said what unless asked for."""
    await add(make_interaction(fake_bot), seeded, days="mon")
    async with database.session() as db:
        [rule] = await repo.list_recurring_classes(db)
    assert rule.anonymous is True


async def test_the_default_follows_the_academy_setting(database, seeded, fake_bot, fake_settings):
    fake_settings.default_anonymous = False
    await add(make_interaction(fake_bot), seeded, days="tue")
    async with database.session() as db:
        [rule] = await repo.list_recurring_classes(db)
    assert rule.anonymous is False


async def test_a_class_can_still_be_made_identified_explicitly(database, seeded, fake_bot):
    interaction = make_interaction(fake_bot)
    await add(interaction, seeded, days="wed", anonymous=False)
    assert "identified" in text_of(interaction)
    async with database.session() as db:
        [rule] = await repo.list_recurring_classes(db)
    assert rule.anonymous is False
