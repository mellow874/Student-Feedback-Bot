"""Scheduled triggers.

One interval job does three things every tick:

* materialise the timetable -- create real sessions for recurring classes that
  are about to end, so nobody schedules next Monday's class by hand;
* open the feedback window for SCHEDULED sessions whose ``scheduled_end`` has
  passed (this is the "zero manual effort" path), and
* close OPEN sessions whose window has elapsed, posting the summary to the
  mentors channel so results land there within minutes.

The order matters: materialising first means a class that ended a minute ago is
created and opened in the same tick.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.interval import IntervalTrigger

from feedback_bot.db import repositories as repo
from feedback_bot.logging_config import get_logger
from feedback_bot.services.session_service import (
    SessionStateError,
    close_feedback,
    open_feedback,
)
from feedback_bot.services.timetable import materialise_timetable

if TYPE_CHECKING:
    from feedback_bot.bot.client import FeedbackBot

log = get_logger(__name__)

JOB_ID = "feedback-lifecycle-tick"


class FeedbackScheduler:
    """Owns the APScheduler instance and the lifecycle tick."""

    def __init__(self, bot: FeedbackBot) -> None:
        self.bot = bot
        self.scheduler = AsyncIOScheduler(timezone=bot.settings.tz)

    def start(self) -> None:
        self.scheduler.add_job(
            self.tick,
            trigger=IntervalTrigger(seconds=self.bot.settings.scheduler_interval_seconds),
            id=JOB_ID,
            name="Open due sessions and close expired ones",
            max_instances=1,
            coalesce=True,
            misfire_grace_time=300,
            replace_existing=True,
            next_run_time=datetime.now(self.bot.settings.tz),
        )
        self.scheduler.start()
        log.info(
            "scheduler.started",
            interval_seconds=self.bot.settings.scheduler_interval_seconds,
            timezone=self.bot.settings.timezone,
        )

    async def shutdown(self) -> None:
        if self.scheduler.running:
            self.scheduler.shutdown(wait=False)
            log.info("scheduler.stopped")

    async def tick(self) -> None:
        """Run both lifecycle sweeps; never let one failure stop the job."""
        now = datetime.now(UTC)
        try:
            await self.materialise_timetable(now)
        except Exception as exc:
            log.exception("scheduler.timetable_sweep_failed", error=str(exc))
        try:
            await self.open_due_sessions(now)
        except Exception as exc:
            log.exception("scheduler.open_sweep_failed", error=str(exc))
        try:
            await self.close_expired_sessions(now)
        except Exception as exc:
            log.exception("scheduler.close_sweep_failed", error=str(exc))

    async def materialise_timetable(self, now: datetime) -> int:
        """Create sessions for timetabled classes ending soon."""
        report = await materialise_timetable(
            self.bot.database,
            tz=self.bot.settings.tz,
            horizon_hours=self.bot.settings.timetable_horizon_hours,
            now=now,
        )
        return report.sessions_created

    async def open_due_sessions(self, now: datetime) -> int:
        """Open every SCHEDULED session whose end time has passed."""
        async with self.bot.database.session() as db:
            due = [training.id for training in await repo.due_scheduled_sessions(db, now=now)]

        opened = 0
        for session_id in due:
            try:
                _, report = await open_feedback(self.bot, session_id, now=now)
            except SessionStateError as exc:
                log.warning("scheduler.open_skipped", session_id=session_id, reason=exc.message)
            except Exception as exc:
                log.exception("scheduler.open_failed", session_id=session_id, error=str(exc))
            else:
                opened += 1
                log.info(
                    "scheduler.opened",
                    session_id=session_id,
                    delivered=report.delivered,
                    failed=report.failed,
                )
        return opened

    async def close_expired_sessions(self, now: datetime) -> int:
        """Close every OPEN session past its deadline and report it."""
        async with self.bot.database.session() as db:
            expired = [training.id for training in await repo.expired_open_sessions(db, now=now)]

        closed = 0
        for session_id in expired:
            try:
                await close_feedback(self.bot, session_id, now=now, post_report=True)
            except SessionStateError as exc:
                log.warning("scheduler.close_skipped", session_id=session_id, reason=exc.message)
            except Exception as exc:
                log.exception("scheduler.close_failed", session_id=session_id, error=str(exc))
            else:
                closed += 1
                log.info("scheduler.closed", session_id=session_id)
        return closed
