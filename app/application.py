"""Use cases own the transaction; all messages, state changes and audits commit together."""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from uuid import UUID, uuid4

from app.domain import (
    Actor, ChatIntent, ChatResult, CREATED_TICKET_ANSWER, EXISTING_TICKET_ANSWER,
    FAQContent, FAQRecord, InvalidOperation, MANAGER_ANSWER, MessageRecord, NotFound,
    TicketRecord, TicketStatus, UNKNOWN_ANSWER,
    apply_reply, faq_changes, faq_tokens, rank_faqs, require_ticket_access,
    ticket_changes, validate_assignee,
)
from app.ports import Answerer, FAQResponder, KnowledgeBase, SupportWork


@contextmanager
def transaction(work: SupportWork) -> Iterator[None]:
    """Join the request's existing transaction; never begin a nested SQL transaction."""
    try:
        yield
        work.commit()
    except Exception:
        work.rollback()
        raise


class KnowledgeAnswerer:
    """Select FAQ evidence before asking an optional language-model adapter."""

    def __init__(self, knowledge: KnowledgeBase, responder: FAQResponder):
        self.knowledge = knowledge
        self.responder = responder

    def answer(self, question: str, history: list[dict[str, str]]) -> tuple[str, bool]:
        tokens = faq_tokens(question)
        matches = rank_faqs(self.knowledge.candidates(tokens), tokens) if tokens else []
        if not matches:
            return UNKNOWN_ANSWER, True
        return self.responder.respond(question, matches, history), False


class ChatService:
    """Answer or escalate a message while preserving contact-request serialization."""

    def __init__(self, work: SupportWork, answerer: Answerer):
        self.work = work
        self.answerer = answerer

    def send(self, actor: Actor, message: str, thread_id: UUID | None = None) -> ChatResult:
        work = self.work
        existing_thread = thread_id is not None
        thread_id = thread_id or uuid4()
        intent = ChatIntent.from_message(message)
        with transaction(work):
            if intent.contact_request:
                # Serialize contact requests before message inserts acquire customer FK locks.
                work.lock_customer(actor.id)
            recent = []
            if existing_thread:
                prior = work.messages.recent(actor.id, thread_id)
                if not prior:
                    raise NotFound("Conversation not found")
                recent = [{"role": "user" if item.role == "user" else "assistant", "content": item.content}
                          for item in reversed(prior)]
            user_message_id = work.messages.add(thread_id, actor.id, "user", message)
            work.flush()
            wants_manager = intent.wants_manager
            if wants_manager:
                answer = MANAGER_ANSWER
            else:
                answer, wants_manager = self.answerer.answer(message, recent)
            ticket = None
            if wants_manager:
                if intent.contact_request:
                    ticket = work.tickets.latest_active(actor.id)
                    if ticket:
                        answer = EXISTING_TICKET_ANSWER
                        ticket.updated_at = datetime.now(timezone.utc)
                        work.tickets.save(ticket, {"updated_at"})
                        work.audit(actor, "ticket.customer_contacted", "ticket", ticket.id)
                if ticket is None:
                    ticket = work.tickets.create(actor.id, message[:240].strip() or "Запрос поддержки")
                    work.audit(actor, "ticket.created", "ticket", ticket.id, {"source": "chat_escalation"})
                work.messages.link_ticket(user_message_id, ticket.id)
            work.messages.add(thread_id, actor.id, "assistant", answer, ticket.id if ticket else None)
        return ChatResult(thread_id, answer, ticket.id if ticket else None, ticket is not None)


class TicketService:
    """Coordinate ticket access, replies, assignment and audit within one work unit."""

    def __init__(self, work: SupportWork):
        self.work = work

    def for_customer(self, actor: Actor) -> list[TicketRecord]:
        return self.work.tickets.for_customer(actor.id)

    def for_manager(self, status: TicketStatus | None) -> list[TicketRecord]:
        """List tickets for an already authorized support caller."""
        return self.work.tickets.for_manager(status)

    def messages(self, actor: Actor, ticket_id: UUID) -> list[MessageRecord]:
        require_ticket_access(actor, self.work.tickets.get(ticket_id))
        return self.work.messages.for_ticket(ticket_id)

    def reply(self, actor: Actor, ticket_id: UUID, message: str) -> MessageRecord:
        with transaction(self.work):
            ticket = require_ticket_access(actor, self.work.tickets.get(ticket_id))
            previous_status, previous_assignee = ticket.status, ticket.assignee_id
            role, action = apply_reply(ticket, actor)
            message_id = self.work.messages.add(ticket.id, ticket.customer_id, role, message, ticket.id)
            fields = set()
            if ticket.status != previous_status:
                fields.add("status")
            if ticket.assignee_id != previous_assignee:
                fields.add("assignee_id")
            self.work.tickets.save(ticket, fields)
            self.work.audit(actor, action, "ticket", ticket.id)
        return self.work.messages.refreshed(message_id)

    def create(self, actor: Actor, subject: str, message: str) -> TicketRecord:
        with transaction(self.work):
            ticket = self.work.tickets.create(actor.id, subject.strip())
            self.work.audit(actor, "ticket.created", "ticket", ticket.id, {"source": "ticket_form"})
            self.work.messages.add(ticket.id, actor.id, "user", message, ticket.id)
            self.work.messages.add(ticket.id, actor.id, "assistant", CREATED_TICKET_ANSWER, ticket.id)
        return self.work.tickets.refreshed(ticket.id)

    def update(self, actor: Actor, ticket_id: UUID, updates: dict) -> TicketRecord:
        """Apply validated updates; the caller must already be authorized."""
        with transaction(self.work):
            ticket = self.work.tickets.get(ticket_id)
            if ticket is None:
                raise NotFound("Ticket not found")
            if not updates:
                raise InvalidOperation("At least one field is required")
            if "assignee_id" in updates:
                validate_assignee(self.work.actor(updates["assignee_id"]) if updates["assignee_id"] else None)
            changes = ticket_changes(ticket, updates)
            for key, value in updates.items():
                setattr(ticket, key, value)
            self.work.tickets.save(ticket, set(updates))
            if changes:
                self.work.audit(actor, "ticket.updated", "ticket", ticket.id, changes)
        return self.work.tickets.refreshed(ticket.id)


class FAQService:
    """Publish FAQ changes with content-free audit details in the same transaction."""

    def __init__(self, work: SupportWork):
        self.work = work

    def published(self) -> list[FAQRecord]:
        return self.work.faqs.published()

    def for_manager(self) -> list[FAQRecord]:
        """List articles for an already authorized help-center caller."""
        return self.work.faqs.for_manager()

    def create(self, actor: Actor, content: FAQContent) -> FAQRecord:
        """Create validated article content for an already authorized caller."""
        with transaction(self.work):
            faq = self.work.faqs.create(content)
            self.work.audit(actor, "faq.created", "faq", faq.id, {"is_published": faq.is_published})
        return self.work.faqs.refreshed(faq.id)

    def edit(self, actor: Actor, faq_id: UUID, content: FAQContent) -> FAQRecord:
        """Replace validated article content for an already authorized caller."""
        with transaction(self.work):
            faq = self.work.faqs.get(faq_id)
            if faq is None:
                raise NotFound("FAQ not found")
            changes = faq_changes(faq, content)
            self.work.faqs.save(faq_id, content)
            if changes:
                self.work.audit(actor, "faq.updated", "faq", faq.id, changes)
        return self.work.faqs.refreshed(faq_id)
