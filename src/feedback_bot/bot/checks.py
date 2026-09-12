"""Slash-command permission checks.

Every check re-evaluates the caller's roles against the configured role IDs at
invocation time. Discord's ``default_permissions`` is only a UI hint and can be
overridden per guild, so it is never the thing that grants access here.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, TypeVar, cast

import discord
from discord import app_commands

from feedback_bot.permissions import has_admin, has_mentor

if TYPE_CHECKING:
    from feedback_bot.bot.client import FeedbackBot

T = TypeVar("T")


class NotPermitted(app_commands.CheckFailure):
    """Raised (and rendered ephemerally) when a caller lacks the required role."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


def caller_role_ids(interaction: discord.Interaction) -> set[int]:
    """Role IDs of the caller, or an empty set outside a guild."""
    member = interaction.user
    if isinstance(member, discord.Member):
        return {role.id for role in member.roles}
    return set()


def _is_guild_owner(interaction: discord.Interaction) -> bool:
    return interaction.guild is not None and interaction.guild.owner_id == interaction.user.id


def _settings(interaction: discord.Interaction) -> FeedbackBot:
    return cast("FeedbackBot", interaction.client)


def _require_guild(interaction: discord.Interaction) -> None:
    if interaction.guild is None:
        raise NotPermitted("This command can only be used inside the academy server.")


def is_mentor() -> Callable[[T], T]:
    """Allow the mentor role, the admin role, or the guild owner."""

    async def predicate(interaction: discord.Interaction) -> bool:
        _require_guild(interaction)
        settings = _settings(interaction).settings
        if has_mentor(
            caller_role_ids(interaction),
            settings.mentor_role_id,
            settings.admin_role_id,
            is_guild_owner=_is_guild_owner(interaction),
        ):
            return True
        raise NotPermitted("You need the mentor role to use this command.")

    return app_commands.check(predicate)


def is_admin() -> Callable[[T], T]:
    """Allow the admin role or the guild owner only."""

    async def predicate(interaction: discord.Interaction) -> bool:
        _require_guild(interaction)
        settings = _settings(interaction).settings
        if has_admin(
            caller_role_ids(interaction),
            settings.admin_role_id,
            is_guild_owner=_is_guild_owner(interaction),
        ):
            return True
        raise NotPermitted("You need the admin role to use this command.")

    return app_commands.check(predicate)
