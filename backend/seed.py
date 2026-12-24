"""Ensure the default Admin account exists."""

from __future__ import annotations

import bcrypt

from backend.harness.config import BCRYPT_ROUNDS
from backend.harness.db import repo


DEFAULT_USERNAME = "admin"
DEFAULT_PASSWORD = "Admin"


def _hash_default_password() -> str:
    return bcrypt.hashpw(
        DEFAULT_PASSWORD.encode("utf-8"),
        bcrypt.gensalt(rounds=BCRYPT_ROUNDS),
    ).decode("utf-8")


def ensure_default_admin() -> None:
    """Create the default Admin user if it does not already exist."""
    if repo.get_user_by_username(DEFAULT_USERNAME) is None:
        repo.create_user(DEFAULT_USERNAME, _hash_default_password())
