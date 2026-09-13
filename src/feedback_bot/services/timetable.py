"""Turning the timetable into sessions.

A recurring class says "every Monday at 10:00". Shortly before each occurrence
ends, this creates the real session row that the rest of the bot already knows
how to open, prompt and report on.

Each session is created in its own transaction. A unique-constraint violation
forces a rollback, and rolling back a shared transaction would discard the
sessions created earlier in the same sweep -- so they must not share one.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, tzinfo

from feedback_bot.db import repositories as repo
from feedback_bot.db.engine import Database
from feedback_bot.db.models import RecurringClass
from feedback_bot.logging_config import get_logger
from feedback_bot.scheduling import ClassSlot, occurrence_ends_between, session_title
from feedback_bot.timeutils import now_utc

log = get_logger(__name__)

# How far back to look, so a class missed during a short outage still gets its
# feedback window rather than being silently skipped.
BACKFILL_HOURS = 12


def slot_of(rule: RecurringClass) -> ClassSlot:
    return ClassSlot(
        weekday=rule.weekday,
        start_time=rule.start_time,
        duration_minutes=rule.duration_minutes,
    )


@dataclass(frozen=True, slots=True)
class RuleSpec:
    """A rule flattened to plain data, so no ORM object outlives its session."""

    rule_id: int
    slot: ClassSlot
    title: str
    cohort_id: int
    module_id: int
    mentor_id: int
    anonymous: bool

    @classmethod
    def of(cls, rule: RecurringClass) -> RuleSpec:
        return cls(
            rule_id=rule.id,
            slot=slot_of(rule),
            title=rule.title,
            cohort_id=rule.cohort_id,
            module_id=rule.module_id,
            mentor_id=rule.mentor_id,
            anonymous=rule.anonymous,
        )


@dataclass(frozen=True, slots=True)
class MaterialisationReport:
    """What one sweep of the timetable produced."""

    rules_considered: int = 0
    sessions_created: int = 0
    already_present: int = 0


async def materialise_timetable(
    database: Database,
    *,
    tz: tzinfo,
    horizon_hours: int = 24,
    now: datetime | None = None,
) -> MaterialisationReport:
    """Create sessions for every timetabled class ending in the window."""
    moment = now or now_utc()
    after = moment - timedelta(hours=BACKFILL_HOURS)
    until = moment + timedelta(hours=horizon_hours)

    async with database.session() as db:
        specs = [
            RuleSpec.of(rule) for rule in await repo.list_recurring_classes(db, active_only=True)
        ]

    created = present = 0
    for spec in specs:
        ends = occurrence_ends_between(spec.slot, tz, after=after, until=until)
        if not ends:
            continue
        async with database.session() as db:
            existing = await repo.materialised_ends(
                db, rule_id=spec.rule_id, after=after, until=until
            )
        for end in ends:
            if end in existing:
                present += 1
                continue
            if await _create_one(database, spec, end, tz):
                created += 1
            else:
                present += 1

    report = MaterialisationReport(
        rules_considered=len(specs), sessions_created=created, already_present=present
    )
    if created:
        log.info(
            "timetable.materialised",
            rules=report.rules_considered,
            created=created,
            already_present=present,
        )
    return report


async def _create_one(database: Database, spec: RuleSpec, end: datetime, tz: tzinfo) -> bool:
    """Create one session; False if another sweep beat us to that timeslot."""
    async with database.session() as db:
        try:
            training = await repo.create_session(
                db,
                title=session_title(spec.title, end, tz),
                module_id=spec.module_id,
                mentor_id=spec.mentor_id,
                cohort_id=spec.cohort_id,
                scheduled_end=end,
                anonymous=spec.anonymous,
                recurring_class_id=spec.rule_id,
            )
        except repo.DuplicateRecordError:
            return False
        session_id = training.id

    log.info(
        "timetable.session_created",
        rule_id=spec.rule_id,
        session_id=session_id,
        cohort_id=spec.cohort_id,
        scheduled_end=end.isoformat(),
    )
    return True
