import getpass
import sys

from sqlalchemy import select
from pydantic import EmailStr, TypeAdapter, ValidationError

from app.database import SessionLocal
from app.models import User, UserRole
from app.security import hash_password


def main() -> None:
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

    with SessionLocal.begin() as db:
        if db.scalar(select(User.id).where(User.email == email)):
            sys.exit("An account with this email already exists")
        db.add(User(email=email, name=name, password_hash=hash_password(password), role=UserRole.admin))


if __name__ == "__main__":
    main()
