"""Permission enforcement at the Discord layer.

The pure rules are covered in ``test_permissions.py``; these tests confirm the
slash-command checks actually apply them, and that no command is unguarded.
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock

import discord
import pytest
from discord import app_commands

from feedback_bot.bot.checks import NotPermitted, is_admin, is_mentor
from feedback_bot.bot.cogs import ALL_GROUPS

ADMIN_ROLE = 111
MENTOR_ROLE = 222
OTHER_ROLE = 333
CALLER_ID = 555


def predicate_of(decorator):
    """Pull the predicate out of an ``app_commands.check`` decorator."""

    async def dummy(interaction):  # pragma: no cover - never called
        return True

    return decorator(dummy).__discord_app_commands_checks__[0]


def make_interaction(role_ids, *, in_guild: bool = True, is_owner: bool = False):
    member = MagicMock(spec=discord.Member)
    member.id = CALLER_ID
    member.roles = [SimpleNamespace(id=role_id) for role_id in role_ids]

    client = MagicMock()
    client.settings = SimpleNamespace(admin_role_id=ADMIN_ROLE, mentor_role_id=MENTOR_ROLE)

    interaction = MagicMock(spec=discord.Interaction)
    interaction.user = member
    interaction.client = client
    interaction.guild = SimpleNamespace(owner_id=CALLER_ID if is_owner else 1) if in_guild else None
    return interaction


async def test_mentor_check_allows_the_mentor_role():
    assert await predicate_of(is_mentor())(make_interaction([MENTOR_ROLE])) is True


async def test_mentor_check_allows_admins_and_the_owner():
    assert await predicate_of(is_mentor())(make_interaction([ADMIN_ROLE])) is True
    assert await predicate_of(is_mentor())(make_interaction([], is_owner=True)) is True


async def test_mentor_check_rejects_everyone_else():
    with pytest.raises(NotPermitted, match="mentor role"):
        await predicate_of(is_mentor())(make_interaction([OTHER_ROLE]))
    with pytest.raises(NotPermitted):
        await predicate_of(is_mentor())(make_interaction([]))


async def test_admin_check_rejects_mentors():
    with pytest.raises(NotPermitted, match="admin role"):
        await predicate_of(is_admin())(make_interaction([MENTOR_ROLE]))


async def test_admin_check_allows_admins_and_the_owner():
    assert await predicate_of(is_admin())(make_interaction([ADMIN_ROLE])) is True
    assert await predicate_of(is_admin())(make_interaction([], is_owner=True)) is True


@pytest.mark.parametrize("check", [is_mentor, is_admin])
async def test_checks_refuse_to_run_outside_a_guild(check):
    """Roles only exist in a guild, so a DM invocation can never be trusted."""
    with pytest.raises(NotPermitted, match="academy server"):
        await predicate_of(check())(make_interaction([ADMIN_ROLE], in_guild=False))


def test_checks_are_a_check_failure_so_the_tree_handles_them():
    assert issubclass(NotPermitted, app_commands.CheckFailure)


def test_every_command_is_guarded_by_a_check():
    unguarded = [
        command.qualified_name
        for group in ALL_GROUPS
        for command in group.walk_commands()
        if isinstance(command, app_commands.Command) and not command.checks
    ]
    assert unguarded == []


def test_every_group_is_guild_only():
    """Guild-only keeps the commands out of DMs, where roles cannot be read."""
    assert all(group.guild_only for group in ALL_GROUPS)
