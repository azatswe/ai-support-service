"""Persistence adapter for interactive administrator and environment manager seeds."""

from collections.abc import Callable

from sqlalchemy import select

from app.db.models import User
from app.db.session import SessionLocal
from app.domain.types import UserRole


def create_staff_account(
    email: str, name: str, password_hash_factory: Callable[[], str], role: UserRole
) -> bool:
    """Check duplicates before deriving a hash, then insert in one transaction."""
    with SessionLocal.begin() as db:
        if db.scalar(select(User.id).where(User.email == email)):
            return False
        db.add(
            User(
                email=email, name=name, password_hash=password_hash_factory(), role=role
            )
        )
    return True
