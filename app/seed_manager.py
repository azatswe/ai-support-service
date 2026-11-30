import os
import sys

from sqlalchemy import select

from app.database import SessionLocal
from app.models import User, UserRole
from app.security import hash_password


def main() -> None:
    email = os.environ.get("MANAGER_EMAIL", "").strip().lower()
    name = os.environ.get("MANAGER_NAME", "Support Manager").strip()
    password = os.environ.get("MANAGER_PASSWORD", "")
    if not email or len(password) < 12:
        sys.exit("Set MANAGER_EMAIL and MANAGER_PASSWORD with at least 12 characters")
    with SessionLocal.begin() as db:
        if db.scalar(select(User.id).where(User.email == email)):
            sys.exit("Manager email already exists")
        db.add(User(email=email, name=name, password_hash=hash_password(password), role=UserRole.manager))


if __name__ == "__main__":
    main()
