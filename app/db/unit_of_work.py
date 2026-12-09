"""SQLAlchemy adapters: query shape and ORM identity stay outside use cases."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models import User
from app.db.repositories.accounts import SqlAccounts
from app.db.repositories.admin import SqlAdministration
from app.db.repositories.audit import record_audit
from app.db.repositories.faq import SqlKnowledgeBase
from app.db.repositories.messages import SqlMessages
from app.db.repositories.records import actor_record
from app.db.repositories.tickets import SqlTickets
from app.domain import Actor
from app.domain.errors import PersistenceConflict


class SqlSupportWork:
    """One request-scoped session, shared with authentication; never commits implicitly.

    Repositories may flush generated IDs, but the application commits once after
    staging every message, ticket/FAQ change and audit. A failed use case rolls
    back here; the get_db dependency remains responsible for closing the session.
    """

    def __init__(self, db: Session):
        self.db = db
        self.tickets = SqlTickets(db)
        self.messages = SqlMessages(db)
        self.faqs = SqlKnowledgeBase(db)

    def lock_customer(self, customer_id: UUID) -> None:
        """Serialize contact operations on the customer before staging messages."""
        self.db.execute(select(User.id).where(User.id == customer_id).with_for_update())

    def actor(self, actor_id: UUID) -> Actor | None:
        """Load the minimal support actor snapshot for an account ID."""
        user = self.db.get(User, actor_id)
        return actor_record(user) if user is not None else None

    def audit(
        self,
        actor: Actor,
        action: str,
        target_type: str,
        target_id: UUID,
        details: dict | None = None,
    ) -> None:
        """Stage an audit event in the same session as the support changes."""
        record_audit(self.db, actor, action, target_type, target_id, details)

    def flush(self) -> None:
        """Send staged writes to the database without committing."""
        self.db.flush()

    def commit(self) -> None:
        """Commit all staged support changes as one transaction."""
        self.db.commit()

    def rollback(self) -> None:
        """Discard the current request transaction after a failed use case."""
        self.db.rollback()


class SqlAccountWork:
    """Account/admin transaction adapter translating integrity failures at the boundary."""

    def __init__(self, db: Session):
        self.db = db
        self.accounts = SqlAccounts(db)
        self.administration = SqlAdministration(db)

    def audit(
        self,
        actor: Actor,
        action: str,
        target_type: str,
        target_id: UUID | None = None,
        details: dict | None = None,
    ) -> None:
        """Stage an account-operation audit in the shared transaction."""
        record_audit(self.db, actor, action, target_type, target_id, details)

    def flush(self) -> None:
        """Flush staged account changes and translate integrity conflicts."""
        try:
            self.db.flush()
        except IntegrityError as error:
            raise PersistenceConflict() from error

    def commit(self) -> None:
        """Commit account changes and translate persistence conflicts."""
        try:
            self.db.commit()
        except IntegrityError as error:
            raise PersistenceConflict() from error

    def rollback(self) -> None:
        """Roll back all account changes from the failed operation."""
        self.db.rollback()
