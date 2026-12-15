"""SQLAlchemy adapters: query shape and ORM identity stay outside use cases."""

from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import ChatMessage
from app.db.repositories.records import message_record
from app.domain import MessageRecord


class SqlMessages:
    """Stage conversation messages and return bounded, ordered history."""

    def __init__(self, db: Session):
        self.db = db
        self.pending: dict[UUID, ChatMessage] = {}

    def recent(self, customer_id: UUID, thread_id: UUID) -> list[MessageRecord]:
        """Return the latest eight messages for one customer-owned thread, newest first."""
        rows = self.db.scalars(
            select(ChatMessage)
            .where(
                ChatMessage.customer_id == customer_id,
                ChatMessage.thread_id == thread_id,
            )
            .order_by(ChatMessage.created_at.desc())
            .limit(8)
        ).all()
        return [message_record(row) for row in rows]

    def for_ticket(self, ticket_id: UUID) -> list[MessageRecord]:
        """Return the first 500 ticket messages in stable chronological order."""
        rows = self.db.scalars(
            select(ChatMessage)
            .where(ChatMessage.ticket_id == ticket_id)
            .order_by(ChatMessage.created_at, ChatMessage.id)
            .limit(500)
        ).all()
        return [message_record(row) for row in rows]

    def add(
        self,
        thread_id: UUID,
        customer_id: UUID,
        role: str,
        content: str,
        ticket_id: UUID | None = None,
        *,
        staff_author_id: UUID | None = None,
    ) -> UUID:
        """Stage a message with a known ID; the application decides when to flush."""
        row = ChatMessage(
            id=uuid4(),
            thread_id=thread_id,
            customer_id=customer_id,
            role=role,
            staff_author_id=staff_author_id,
            content=content,
            ticket_id=ticket_id,
        )
        self.db.add(row)
        self.pending[row.id] = row
        return row.id

    def link_ticket(self, message_id: UUID, ticket_id: UUID) -> None:
        """Attach a message staged by this repository to its escalation ticket."""
        self.pending[message_id].ticket_id = ticket_id

    def refreshed(self, message_id: UUID) -> MessageRecord:
        """Reload a staged message after its transaction commits."""
        row = self.pending[message_id]
        self.db.refresh(row)
        return message_record(row)
