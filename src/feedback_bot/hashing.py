"""Irreversible student identity hashing.

The hash is the dedup key for ``(session_id, student_hash)``. It is stored for
every response -- anonymous or not -- so the unique constraint can stop a second
submission without the database ever needing the student's Discord ID in an
anonymous session.
"""

from __future__ import annotations

import hashlib
import hmac


def student_hash(session_id: int, discord_user_id: int, secret: str) -> str:
    """sha256 over session id, Discord user id and the server secret.

    Field separators are included so that (session 11, user 2) and
    (session 1, user 12) cannot collide. Without ``secret`` the digest cannot be
    linked back to a user except by brute-forcing the secret itself.
    """
    if not secret:
        raise ValueError("HASH_SECRET must not be empty")
    payload = f"{session_id}:{discord_user_id}:{secret}".encode()
    return hashlib.sha256(payload).hexdigest()


def hashes_match(candidate: str, expected: str) -> bool:
    """Constant-time comparison for the rare case of comparing digests."""
    return hmac.compare_digest(candidate, expected)
