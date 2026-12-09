"""Account persistence and atomic MFA compare-and-set operations."""

from dataclasses import fields
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models import User
from app.domain.errors import PersistenceConflict
from app.domain.records import Account


def account_record(row: User) -> Account:
    """Detach all fields needed internally; never serialize this record directly."""
    return Account(
        **{field.name: getattr(row, field.name) for field in fields(Account)}
    )


class SqlAccounts:
    """Stage account writes in the request session without committing."""

    def __init__(self, db: Session):
        self.db = db
        self.loaded: dict[UUID, User] = {}

    def _record(self, row: User) -> Account:
        self.loaded[row.id] = row
        return account_record(row)

    def get(self, user_id: UUID) -> Account | None:
        """Load an account snapshot and retain its ORM original for this request."""
        row = self.db.get(User, user_id)
        return self._record(row) if row is not None else None

    def by_email(self, email: str) -> Account | None:
        """Find an account by its already-normalized email address."""
        row = self.db.scalar(select(User).where(User.email == email))
        return self._record(row) if row is not None else None

    def email_exists(self, email: str) -> bool:
        """Check email existence without loading the full account."""
        return self.db.scalar(select(User.id).where(User.email == email)) is not None

    def create(self, **values) -> Account:
        """Stage an account and flush defaults; the work unit owns commit or rollback."""
        row = User(**values)
        self.db.add(row)
        try:
            self.db.flush()
        except IntegrityError as error:
            raise PersistenceConflict() from error
        return self._record(row)

    def save(self, user_id: UUID, updates: dict) -> None:
        """Stage only supplied account fields on the retained ORM object."""
        row = self.db.get(User, user_id)
        for field, value in updates.items():
            setattr(row, field, value)

    def refreshed(self, user_id: UUID) -> Account:
        """Reload persisted account values after the caller commits."""
        row = self.db.get(User, user_id)
        self.db.refresh(row)
        return self._record(row)

    def complete_mfa_setup(self, account: Account, counter: int, hashes: str) -> bool:
        """Enable exactly the observed secret and a strictly newer TOTP counter."""
        result = self.db.execute(
            update(User)
            .where(
                User.id == account.id,
                User.mfa_enabled.is_(False),
                User.mfa_secret_encrypted == account.mfa_secret_encrypted,
                (User.mfa_last_counter.is_(None) | (User.mfa_last_counter < counter)),
            )
            .values(
                mfa_enabled=True, mfa_recovery_hashes=hashes, mfa_last_counter=counter
            )
        )
        return result.rowcount == 1

    def advance_mfa_counter(self, user_id: UUID, counter: int) -> bool:
        """Consume a TOTP counter only once, including across independent sessions."""
        result = self.db.execute(
            update(User)
            .where(
                User.id == user_id,
                (User.mfa_last_counter.is_(None) | (User.mfa_last_counter < counter)),
            )
            .values(mfa_last_counter=counter)
        )
        return result.rowcount == 1

    def consume_recovery_hash(
        self, user_id: UUID, previous: str, remaining: str
    ) -> bool:
        """Replace the exact previously observed recovery-code set atomically."""
        result = self.db.execute(
            update(User)
            .where(User.id == user_id, User.mfa_recovery_hashes == previous)
            .values(mfa_recovery_hashes=remaining)
        )
        return result.rowcount == 1
