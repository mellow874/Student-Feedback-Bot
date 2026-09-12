"""Server-side permission rules. Pure -- no Discord imports.

Role checks are evaluated against the configured role IDs on every invocation
rather than relying on Discord's default_permissions, which a guild admin can
silently override.
"""

from __future__ import annotations

from collections.abc import Iterable


def has_admin(role_ids: Iterable[int], admin_role_id: int, *, is_guild_owner: bool = False) -> bool:
    """True when the caller holds the admin role (or owns the guild)."""
    return is_guild_owner or admin_role_id in set(role_ids)


def has_mentor(
    role_ids: Iterable[int],
    mentor_role_id: int,
    admin_role_id: int,
    *,
    is_guild_owner: bool = False,
) -> bool:
    """True for "mentor role or above": mentor, admin, or the guild owner."""
    ids = set(role_ids)
    return is_guild_owner or mentor_role_id in ids or admin_role_id in ids
