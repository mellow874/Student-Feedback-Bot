"""The student hash: stable, secret-dependent, and not reversible without it."""

from __future__ import annotations

import hashlib

import pytest

from feedback_bot.hashing import hashes_match, student_hash

SECRET = "server-secret"


def test_hash_is_deterministic():
    assert student_hash(1, 42, SECRET) == student_hash(1, 42, SECRET)


def test_hash_is_sha256_hex():
    digest = student_hash(1, 42, SECRET)
    assert len(digest) == 64
    assert int(digest, 16) >= 0


def test_hash_differs_per_session_and_per_user():
    assert student_hash(1, 42, SECRET) != student_hash(2, 42, SECRET)
    assert student_hash(1, 42, SECRET) != student_hash(1, 43, SECRET)


def test_separators_prevent_id_collisions():
    # Without separators, (11, 2) and (1, 12) would concatenate identically.
    assert student_hash(11, 2, SECRET) != student_hash(1, 12, SECRET)


def test_hash_depends_on_the_secret():
    assert student_hash(1, 42, SECRET) != student_hash(1, 42, "other-secret")


def test_hash_cannot_be_recomputed_without_the_secret():
    digest = student_hash(1, 42, SECRET)
    # Knowing the session and user ids is not enough to reproduce the digest.
    assert digest != hashlib.sha256(b"1:42:").hexdigest()
    assert digest != hashlib.sha256(b"1:42").hexdigest()


def test_empty_secret_is_rejected():
    with pytest.raises(ValueError, match="HASH_SECRET"):
        student_hash(1, 42, "")


def test_hashes_match_is_a_plain_equality_check():
    assert hashes_match(student_hash(1, 42, SECRET), student_hash(1, 42, SECRET))
    assert not hashes_match(student_hash(1, 42, SECRET), student_hash(1, 43, SECRET))
