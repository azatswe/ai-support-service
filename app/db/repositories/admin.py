"""Administrator queries preserve established filtering, ordering and limits."""

from dataclasses import asdict
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.db.models import FAQ, AuditEvent, Ticket, User
from app.db.repositories.accounts import account_record
from app.domain.records import Account, AuditRecord, FAQContent
from app.domain.types import TicketStatus, UserRole


class SqlAdministration:
    """Read administrator views and stage bulk FAQ creation without a commit."""

    def __init__(self, db: Session):
        self.db = db

    def users(self, search: str | None, limit: int) -> list[Account]:
        """Return newest accounts with optional case-insensitive search and a caller limit."""
        query = select(User).order_by(User.created_at.desc()).limit(limit)
        if search and search.strip():
            term = f"%{search.strip()}%"
            query = query.where(
                or_(
                    User.name.ilike(term),
                    User.email.ilike(term),
                    User.telegram_username.ilike(term),
                )
            )
        return [account_record(row) for row in self.db.scalars(query).all()]

    def managers(self) -> list[Account]:
        """List manager accounts by display name for analytics."""
        return [
            account_record(row)
            for row in self.db.scalars(
                select(User).where(User.role == UserRole.manager).order_by(User.name)
            ).all()
        ]

    def ticket_counts(self) -> list[tuple[UUID, TicketStatus, int]]:
        """Group assigned tickets by assignee and status for service-level aggregation."""
        rows = self.db.execute(
            select(Ticket.assignee_id, Ticket.status, func.count(Ticket.id))
            .where(Ticket.assignee_id.is_not(None))
            .group_by(Ticket.assignee_id, Ticket.status)
        ).all()
        return [(assignee_id, status, count) for assignee_id, status, count in rows]

    def audit_history(self, limit: int, before: UUID | None) -> list[AuditRecord]:
        """Read a bounded audit page before an optional stable cursor."""
        query = (
            select(AuditEvent)
            .order_by(AuditEvent.created_at.desc(), AuditEvent.id.desc())
            .limit(limit)
        )
        if before:
            cursor = self.db.get(AuditEvent, before)
            if cursor:
                query = query.where(
                    (AuditEvent.created_at < cursor.created_at)
                    | (
                        (AuditEvent.created_at == cursor.created_at)
                        & (AuditEvent.id < cursor.id)
                    )
                )
        return [
            AuditRecord(
                row.id,
                row.actor_id,
                row.actor_name,
                row.action,
                row.target_type,
                row.target_id,
                row.details,
                row.created_at,
            )
            for row in self.db.scalars(query).all()
        ]

    def faq_exists(self, question: str, category: str) -> bool:
        """Check the existing question/category pair using database case folding."""
        return (
            self.db.scalar(
                select(FAQ.id)
                .where(
                    func.lower(FAQ.question) == question.lower(),
                    func.lower(FAQ.category) == category.lower(),
                )
                .limit(1)
            )
            is not None
        )

    def add_faqs(self, candidates: list[FAQContent]) -> None:
        """Stage all validated article candidates without committing."""
        self.db.add_all([FAQ(**asdict(item)) for item in candidates])
