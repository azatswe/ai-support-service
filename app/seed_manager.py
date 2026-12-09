"""Provision a staff account using the established command-line interface."""

import os
import sys

from app.db.provisioning import create_staff_account
from app.domain.types import UserRole
from app.security.passwords import hash_password


def main() -> None:
    """Read legacy manager seed inputs and delegate the insert to persistence."""
    email = os.environ.get("MANAGER_EMAIL", "").strip().lower()
    name = os.environ.get("MANAGER_NAME", "Support Manager").strip()
    password = os.environ.get("MANAGER_PASSWORD", "")
    if not email or len(password) < 12:
        sys.exit("Set MANAGER_EMAIL and MANAGER_PASSWORD with at least 12 characters")
    if not create_staff_account(
        email, name, lambda: hash_password(password), UserRole.manager
    ):
        sys.exit("Manager email already exists")


if __name__ == "__main__":
    main()
