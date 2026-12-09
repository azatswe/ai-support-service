"""Provision a staff account using the established command-line interface."""

import getpass
import sys

from pydantic import EmailStr, TypeAdapter, ValidationError

from app.db.provisioning import create_staff_account
from app.domain.types import UserRole
from app.security.passwords import hash_password


def main() -> None:
    """Validate interactive administrator input and delegate the insert to persistence."""
    raw_email = input("Administrator email: ").strip()
    name = input("Administrator name: ").strip()
    password = getpass.getpass("Password (12-128 characters): ")
    confirmation = getpass.getpass("Confirm password: ")
    try:
        email = str(TypeAdapter(EmailStr).validate_python(raw_email)).lower()
    except ValidationError:
        sys.exit("Provide a valid email address")
    if not name or not 12 <= len(password) <= 128:
        sys.exit("Provide a name and password of 12-128 characters")
    if password != confirmation:
        sys.exit("Passwords do not match")

    if not create_staff_account(
        email, name, lambda: hash_password(password), UserRole.admin
    ):
        sys.exit("An account with this email already exists")


if __name__ == "__main__":
    main()
