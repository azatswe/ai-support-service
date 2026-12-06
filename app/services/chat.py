"""Use cases own the transaction; all messages, state changes and audits commit together."""

from datetime import datetime, timezone
from uuid import UUID, uuid4

from app.domain import (
    EXISTING_TICKET_ANSWER,
    MANAGER_ANSWER,
    UNKNOWN_ANSWER,
    Actor,
    ChatIntent,
    ChatResult,
    NotFound,
    faq_tokens,
    rank_faqs,
)
from app.services.ports.support import (
    Answerer,
    FAQResponder,
    KnowledgeBase,
    SupportWork,
)
from app.services.transaction import transaction


class KnowledgeAnswerer:
    """Select FAQ evidence before asking an optional language-model adapter."""

    def __init__(self, knowledge: KnowledgeBase, responder: FAQResponder):
        self.knowledge = knowledge
        self.responder = responder

    def answer(self, question: str, history: list[dict[str, str]]) -> tuple[str, bool]:
        """Rank FAQ evidence and return an answer with its escalation decision."""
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

    def send(
        self, actor: Actor, message: str, thread_id: UUID | None = None
    ) -> ChatResult:
        """Persist a chat exchange and optional ticket together, or roll back all writes."""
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
                recent = [
                    {
                        "role": "user" if item.role == "user" else "assistant",
                        "content": item.content,
                    }
                    for item in reversed(prior)
                ]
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
                        work.audit(
                            actor, "ticket.customer_contacted", "ticket", ticket.id
                        )
                if ticket is None:
                    ticket = work.tickets.create(
                        actor.id, message[:240].strip() or "Запрос поддержки"
                    )
                    work.audit(
                        actor,
                        "ticket.created",
                        "ticket",
                        ticket.id,
                        {"source": "chat_escalation"},
                    )
                work.messages.link_ticket(user_message_id, ticket.id)
            work.messages.add(
                thread_id, actor.id, "assistant", answer, ticket.id if ticket else None
            )
        return ChatResult(
            thread_id, answer, ticket.id if ticket else None, ticket is not None
        )
