"""Slash-command groups, registered onto the tree at startup."""

from discord import app_commands

from feedback_bot.bot.cogs.admin import admin_group
from feedback_bot.bot.cogs.feedback import feedback_group
from feedback_bot.bot.cogs.nps import nps_group
from feedback_bot.bot.cogs.report import report_group
from feedback_bot.bot.cogs.schedule import schedule_group
from feedback_bot.bot.cogs.session import session_group

ALL_GROUPS: tuple[app_commands.Group, ...] = (
    session_group,
    schedule_group,
    feedback_group,
    nps_group,
    report_group,
    admin_group,
)

__all__ = ["ALL_GROUPS"]
