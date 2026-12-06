"""SQLAlchemy adapters: query shape and ORM identity stay outside use cases."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Ticket
from app.db.repositories.records import ticket_record
from app.domain import ACTIVE_TICKET_STATUSES, TicketRecord, TicketStatus


class SqlTickets:
    """Map ordered ticket reads and operation-owned field updates to SQLAlchemy."""

    def __init__(self, db: Session):
        self.db = db
        # Retain ORM originals so no-op assignments preserve change tracking.
        self.loaded: dict[UUID, Ticket] = {}

    def _record(self, row: Ticket) -> TicketRecord:
        self.loaded[row.id] = row
        return ticket_record(row)

    def get(self, ticket_id: UUID) -> TicketRecord | None:
        """Load a snapshot and retain the ORM original for change tracking."""
        row = self.db.get(Ticket, ticket_id)
        return self._record(row) if row is not None else None

    def for_customer(self, customer_id: UUID) -> list[TicketRecord]:
        """Return up to 100 customer tickets ordered by latest update."""
        rows = self.db.scalars(
            select(Ticket)
            .where(Ticket.customer_id == customer_id)
            .order_by(Ticket.updated_at.desc())
            .limit(100)
        ).all()
        return [ticket_record(row) for row in rows]

    def for_manager(self, status: TicketStatus | None) -> list[TicketRecord]:
        """Return up to 300 tickets, optionally filtered by status."""
        query = select(Ticket).order_by(Ticket.updated_at.desc()).limit(300)
        if status:
            query = query.where(Ticket.status == status)
        return [ticket_record(row) for row in self.db.scalars(query).all()]

    def latest_active(self, customer_id: UUID) -> TicketRecord | None:
        """Find the most recently updated active ticket for this customer."""
        row = self.db.scalar(
            select(Ticket)
            .where(
                Ticket.customer_id == customer_id,
                Ticket.status.in_(ACTIVE_TICKET_STATUSES),
            )
            .order_by(Ticket.updated_at.desc(), Ticket.created_at.desc())
            .limit(1)
        )
        return self._record(row) if row is not None else None

    def create(self, customer_id: UUID, subject: str) -> TicketRecord:
        """Stage an open ticket and flush its generated fields without committing."""
        row = Ticket(customer_id=customer_id, subject=subject, status=TicketStatus.open)
        self.db.add(row)
        self.db.flush()
        return self._record(row)

    def save(self, ticket: TicketRecord, fields: set[str]) -> None:
        """Write only fields owned by this operation, not a stale full snapshot."""
        row = self.db.get(Ticket, ticket.id)
        for field in fields:
            setattr(row, field, getattr(ticket, field))

    def refreshed(self, ticket_id: UUID) -> TicketRecord:
        """Reload the persisted ticket after the caller commits."""
        row = self.db.get(Ticket, ticket_id)
        self.db.refresh(row)
        return ticket_record(row)
