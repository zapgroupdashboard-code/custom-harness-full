"""Create a user from the command line.

Usage:
    python -m backend.create_user <username>
"""

from __future__ import annotations

import getpass
import sys

from backend.auth import hash_password, validate_password
from backend.harness.db import repo
from backend.harness.db.engine import init_db
from fastapi import HTTPException


def _read_password() -> str:
    if sys.stdin.isatty():
        first = getpass.getpass("Password: ")
        second = getpass.getpass("Confirm password: ")
    else:
        first = sys.stdin.readline().rstrip("\n")
        second = sys.stdin.readline().rstrip("\n")
    if first != second:
        raise SystemExit("Passwords do not match.")
    return first


def main(argv: list[str] | None = None) -> None:
    args = argv if argv is not None else sys.argv[1:]
    if len(args) != 1:
        raise SystemExit("Usage: python -m backend.create_user <username>")
    username = args[0].strip().lower()
    if not username:
        raise SystemExit("Username is required.")

    init_db()
    if repo.get_user_by_username(username) is not None:
        raise SystemExit(f"User {username!r} already exists.")

    password = _read_password()
    try:
        validate_password(password)
    except HTTPException as e:
        raise SystemExit(e.detail) from e

    repo.create_user(username, hash_password(password))
    print(f"Created user {username}.")


if __name__ == "__main__":
    main()
