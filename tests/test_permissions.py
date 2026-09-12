"""Server-side permission rules."""

from __future__ import annotations

from feedback_bot.permissions import has_admin, has_mentor

ADMIN = 111
MENTOR = 222
OTHER = 333


def test_admin_requires_the_admin_role():
    assert has_admin([ADMIN], ADMIN)
    assert not has_admin([MENTOR, OTHER], ADMIN)
    assert not has_admin([], ADMIN)


def test_mentor_role_does_not_grant_admin():
    assert not has_admin([MENTOR], ADMIN)


def test_mentor_accepts_mentor_admin_or_owner():
    assert has_mentor([MENTOR], MENTOR, ADMIN)
    assert has_mentor([ADMIN], MENTOR, ADMIN)
    assert has_mentor([], MENTOR, ADMIN, is_guild_owner=True)
    assert not has_mentor([OTHER], MENTOR, ADMIN)


def test_guild_owner_is_always_admin():
    assert has_admin([], ADMIN, is_guild_owner=True)
    assert has_admin([OTHER], ADMIN, is_guild_owner=True)


def test_no_roles_means_no_access():
    assert not has_mentor([], MENTOR, ADMIN)
    assert not has_admin([], ADMIN)
