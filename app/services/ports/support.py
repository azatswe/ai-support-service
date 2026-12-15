"""Application-owned ports. Repositories stage writes; only the unit of work commits."""

from typing import Protocol
from uuid import UUID

from app.domain import (
    Actor,
    FAQContent,
    FAQRecord,
    MessageRecord,
    TicketRecord,
    TicketStatus,
)


class Tickets(Protocol):
    """Read ticket snapshots and stage targeted changes without committing."""

    def get(self, ticket_id: UUID) -> TicketRecord | None: ...
    def for_customer(self, customer_id: UUID) -> list[TicketRecord]: ...
    def for_manager(self, status: TicketStatus | None) -> list[TicketRecord]: ...
    def latest_active(self, customer_id: UUID) -> TicketRecord | None: ...
    def create(self, customer_id: UUID, subject: str) -> TicketRecord: ...
    def save(self, ticket: TicketRecord, fields: set[str]) -> None: ...
    def refreshed(self, ticket_id: UUID) -> TicketRecord: ...


class Messages(Protocol):
    """Stage messages and expose bounded conversation histories."""

    def recent(self, customer_id: UUID, thread_id: UUID) -> list[MessageRecord]:
        """Return up to eight messages, newest first, for this customer/thread."""
        ...

    def for_ticket(self, ticket_id: UUID) -> list[MessageRecord]: ...
    def add(
        self,
        thread_id: UUID,
        customer_id: UUID,
        role: str,
        content: str,
        ticket_id: UUID | None = None,
        *,
        staff_author_id: UUID | None = None,
    ) -> UUID: ...
    def link_ticket(self, message_id: UUID, ticket_id: UUID) -> None: ...
    def refreshed(self, message_id: UUID) -> MessageRecord: ...


class KnowledgeBase(Protocol):
    """Read FAQ snapshots and stage article changes; ranking belongs to the domain."""

    def published(self) -> list[FAQRecord]: ...
    def for_manager(self) -> list[FAQRecord]: ...
    def candidates(self, tokens: list[str]) -> list[FAQRecord]:
        """Return at most fifty published matches before domain ranking."""
        ...

    def get(self, faq_id: UUID) -> FAQRecord | None: ...
    def create(self, content: FAQContent) -> FAQRecord: ...
    def save(self, faq_id: UUID, content: FAQContent) -> None: ...
    def refreshed(self, faq_id: UUID) -> FAQRecord: ...


class SupportWork(Protocol):
    """Request-scoped repositories sharing one explicit commit/rollback boundary."""

    tickets: Tickets
    messages: Messages
    faqs: KnowledgeBase

    def lock_customer(self, customer_id: UUID) -> None: ...
    def actor(self, actor_id: UUID) -> Actor | None: ...
    def audit(
        self,
        actor: Actor,
        action: str,
        target_type: str,
        target_id: UUID,
        details: dict | None = None,
    ) -> None: ...
    def flush(self) -> None: ...
    def commit(self) -> None: ...
    def rollback(self) -> None: ...


class Answerer(Protocol):
    """Return answer text and whether the conversation requires a ticket."""

    def answer(
        self, question: str, history: list[dict[str, str]]
    ) -> tuple[str, bool]: ...


class FAQResponder(Protocol):
    """Compose an answer from a nonempty, relevance-ranked list of FAQ evidence."""

    def respond(
        self, question: str, matches: list[FAQRecord], history: list[dict[str, str]]
    ) -> str: ...
