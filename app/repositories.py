"""SQLAlchemy adapters: query shape and ORM identity stay outside use cases."""

from dataclasses import asdict
from uuid import UUID, uuid4

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.audit import record_audit
from app.domain import (
    ACTIVE_TICKET_STATUSES, Actor, FAQContent, FAQRecord, MessageRecord, TicketRecord, TicketStatus,
)
from app.models import ChatMessage, FAQ, Ticket, User


def actor_record(user: User) -> Actor:
    return Actor(user.id, user.name, user.role, user.can_manage_tickets, user.is_active)


def ticket_record(ticket: Ticket) -> TicketRecord:
    return TicketRecord(ticket.id, ticket.customer_id, ticket.assignee_id, ticket.subject,
                        ticket.status, ticket.priority, ticket.created_at, ticket.updated_at)


def message_record(message: ChatMessage) -> MessageRecord:
    return MessageRecord(message.id, message.thread_id, message.customer_id, message.ticket_id,
                         message.role, message.content, message.created_at)


def faq_record(faq: FAQ) -> FAQRecord:
    return FAQRecord(faq.id, faq.question, faq.answer, faq.category, faq.is_published)


class SqlTickets:
    def __init__(self, db: Session):
        self.db = db
        # Retain ORM originals so no-op assignments preserve change tracking.
        self.loaded: dict[UUID, Ticket] = {}

    def _record(self, row: Ticket) -> TicketRecord:
        self.loaded[row.id] = row
        return ticket_record(row)

    def get(self, ticket_id: UUID) -> TicketRecord | None:
        row = self.db.get(Ticket, ticket_id)
        return self._record(row) if row is not None else None

    def for_customer(self, customer_id: UUID) -> list[TicketRecord]:
        rows = self.db.scalars(select(Ticket).where(Ticket.customer_id == customer_id)
                               .order_by(Ticket.updated_at.desc()).limit(100)).all()
        return [ticket_record(row) for row in rows]

    def for_manager(self, status: TicketStatus | None) -> list[TicketRecord]:
        query = select(Ticket).order_by(Ticket.updated_at.desc()).limit(300)
        if status:
            query = query.where(Ticket.status == status)
        return [ticket_record(row) for row in self.db.scalars(query).all()]

    def latest_active(self, customer_id: UUID) -> TicketRecord | None:
        row = self.db.scalar(select(Ticket).where(
            Ticket.customer_id == customer_id, Ticket.status.in_(ACTIVE_TICKET_STATUSES),
        ).order_by(Ticket.updated_at.desc(), Ticket.created_at.desc()).limit(1))
        return self._record(row) if row is not None else None

    def create(self, customer_id: UUID, subject: str) -> TicketRecord:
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
        row = self.db.get(Ticket, ticket_id)
        self.db.refresh(row)
        return ticket_record(row)


class SqlMessages:
    def __init__(self, db: Session):
        self.db = db
        self.pending: dict[UUID, ChatMessage] = {}

    def recent(self, customer_id: UUID, thread_id: UUID) -> list[MessageRecord]:
        rows = self.db.scalars(select(ChatMessage).where(
            ChatMessage.customer_id == customer_id, ChatMessage.thread_id == thread_id,
        ).order_by(ChatMessage.created_at.desc()).limit(8)).all()
        return [message_record(row) for row in rows]

    def for_ticket(self, ticket_id: UUID) -> list[MessageRecord]:
        rows = self.db.scalars(select(ChatMessage).where(ChatMessage.ticket_id == ticket_id)
                               .order_by(ChatMessage.created_at, ChatMessage.id).limit(500)).all()
        return [message_record(row) for row in rows]

    def add(self, thread_id: UUID, customer_id: UUID, role: str, content: str,
            ticket_id: UUID | None = None) -> UUID:
        row = ChatMessage(id=uuid4(), thread_id=thread_id, customer_id=customer_id,
                          role=role, content=content, ticket_id=ticket_id)
        self.db.add(row)
        self.pending[row.id] = row
        return row.id

    def link_ticket(self, message_id: UUID, ticket_id: UUID) -> None:
        self.pending[message_id].ticket_id = ticket_id

    def refreshed(self, message_id: UUID) -> MessageRecord:
        row = self.pending[message_id]
        self.db.refresh(row)
        return message_record(row)


class SqlKnowledgeBase:
    def __init__(self, db: Session):
        self.db = db
        self.loaded: dict[UUID, FAQ] = {}

    def _record(self, row: FAQ) -> FAQRecord:
        self.loaded[row.id] = row
        return faq_record(row)

    def published(self) -> list[FAQRecord]:
        rows = self.db.scalars(select(FAQ).where(FAQ.is_published.is_(True))
                               .order_by(FAQ.category, FAQ.question).limit(200)).all()
        return [faq_record(row) for row in rows]

    def for_manager(self) -> list[FAQRecord]:
        rows = self.db.scalars(select(FAQ).order_by(FAQ.created_at.desc()).limit(500)).all()
        return [faq_record(row) for row in rows]

    def candidates(self, tokens: list[str]) -> list[FAQRecord]:
        if not tokens:
            return []
        conditions = [FAQ.question.ilike(f"%{token}%") | FAQ.answer.ilike(f"%{token}%") |
                      FAQ.category.ilike(f"%{token}%") for token in tokens]
        rows = self.db.scalars(select(FAQ).where(FAQ.is_published.is_(True), or_(*conditions)).limit(50)).all()
        return [faq_record(row) for row in rows]

    def get(self, faq_id: UUID) -> FAQRecord | None:
        row = self.db.get(FAQ, faq_id)
        return self._record(row) if row is not None else None

    def create(self, content: FAQContent) -> FAQRecord:
        row = FAQ(**asdict(content))
        self.db.add(row)
        self.db.flush()
        return self._record(row)

    def save(self, faq_id: UUID, content: FAQContent) -> None:
        row = self.db.get(FAQ, faq_id)
        for key, value in asdict(content).items():
            setattr(row, key, value)

    def refreshed(self, faq_id: UUID) -> FAQRecord:
        row = self.db.get(FAQ, faq_id)
        self.db.refresh(row)
        return faq_record(row)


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
        self.db.execute(select(User.id).where(User.id == customer_id).with_for_update())

    def actor(self, actor_id: UUID) -> Actor | None:
        user = self.db.get(User, actor_id)
        return actor_record(user) if user is not None else None

    def audit(self, actor: Actor, action: str, target_type: str,
              target_id: UUID, details: dict | None = None) -> None:
        record_audit(self.db, actor, action, target_type, target_id, details)

    def flush(self) -> None:
        self.db.flush()

    def commit(self) -> None:
        self.db.commit()

    def rollback(self) -> None:
        self.db.rollback()
