"""SQLAlchemy adapters: query shape and ORM identity stay outside use cases."""

from app.db.models import FAQ, ChatMessage, Ticket, User
from app.domain import Actor, FAQRecord, MessageRecord, TicketRecord


def actor_record(user: User) -> Actor:
    """Project an ORM user into the minimal domain actor."""
    return Actor(user.id, user.name, user.role, user.can_manage_tickets, user.is_active)


def ticket_record(ticket: Ticket) -> TicketRecord:
    """Detach ticket fields without carrying ORM state into services."""
    return TicketRecord(
        ticket.id,
        ticket.customer_id,
        ticket.assignee_id,
        ticket.subject,
        ticket.status,
        ticket.priority,
        ticket.created_at,
        ticket.updated_at,
    )


def message_record(message: ChatMessage) -> MessageRecord:
    """Detach message fields from ORM identity and relationships."""
    return MessageRecord(
        message.id,
        message.thread_id,
        message.customer_id,
        message.ticket_id,
        message.role,
        message.content,
        message.created_at,
        message.staff_author_id,
    )


def faq_record(faq: FAQ) -> FAQRecord:
    """Detach FAQ fields required for ranking and public responses."""
    return FAQRecord(faq.id, faq.question, faq.answer, faq.category, faq.is_published)
