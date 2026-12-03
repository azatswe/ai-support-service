"""Support policies and records, independent of HTTP and persistence frameworks."""

import enum
import re
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID


class UserRole(str, enum.Enum):
    customer = "customer"
    manager = "manager"
    admin = "admin"


class TicketStatus(str, enum.Enum):
    open = "open"
    in_progress = "in_progress"
    waiting_customer = "waiting_customer"
    resolved = "resolved"


ACTIVE_TICKET_STATUSES = (TicketStatus.open, TicketStatus.in_progress, TicketStatus.waiting_customer)
MANAGER_ANSWER = "Создал обращение и передал его команде поддержки. Менеджер ответит в ближайшее время."
EXISTING_TICKET_ANSWER = "У вас уже есть открытое обращение. Передал сообщение в него — менеджер ответит там же."
UNKNOWN_ANSWER = "Не нашёл ответа в базе знаний и создал обращение для команды поддержки."
CREATED_TICKET_ANSWER = "Обращение создано. Менеджер ответит в ближайшее время."


class SupportError(Exception):
    """An expected business failure; the presentation layer chooses its HTTP status."""


class NotFound(SupportError):
    pass


class PermissionDenied(SupportError):
    pass


class Conflict(SupportError):
    pass


class InvalidOperation(SupportError):
    pass


@dataclass(frozen=True)
class Actor:
    id: UUID
    name: str
    role: UserRole
    can_manage_tickets: bool = False
    is_active: bool = True


@dataclass
class TicketRecord:
    id: UUID
    customer_id: UUID
    assignee_id: UUID | None
    subject: str
    status: TicketStatus
    priority: str
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class MessageRecord:
    id: UUID
    thread_id: UUID
    customer_id: UUID
    ticket_id: UUID | None
    role: str
    content: str
    created_at: datetime


@dataclass(frozen=True)
class FAQRecord:
    id: UUID
    question: str
    answer: str
    category: str
    is_published: bool


@dataclass(frozen=True)
class FAQContent:
    question: str
    answer: str
    category: str
    is_published: bool


@dataclass(frozen=True)
class ChatResult:
    thread_id: UUID
    answer: str
    ticket_id: UUID | None
    escalated: bool


@dataclass(frozen=True)
class ChatIntent:
    contact_request: bool
    wants_manager: bool

    @classmethod
    def from_message(cls, message: str) -> "ChatIntent":
        text = message.lower()
        normalized = " ".join(text.split()).strip(" .!?")
        contact = normalized in {"хочу связаться с менеджером", "связаться с менеджером"}
        return cls(contact, contact or any(term in text for term in (
            "менеджер", "оператор", "специалист", "человек", "manager", "agent", "human",
        )))


def require_ticket_access(actor: Actor, ticket: TicketRecord | None) -> TicketRecord:
    """Hide another customer's ticket, but explicitly reject unprivileged managers."""
    can_manage = actor.role == UserRole.admin or (actor.role == UserRole.manager and actor.can_manage_tickets)
    if actor.role == UserRole.manager and not can_manage:
        raise PermissionDenied("Ticket management permission is required")
    if ticket is None or (not can_manage and ticket.customer_id != actor.id):
        raise NotFound("Ticket not found")
    return ticket


def apply_reply(ticket: TicketRecord, actor: Actor) -> tuple[str, str]:
    """Replies assign support staff; a customer reply resumes a waiting ticket."""
    if ticket.status == TicketStatus.resolved:
        raise Conflict("This ticket is resolved")
    if actor.role in {UserRole.manager, UserRole.admin}:
        ticket.assignee_id = actor.id
        ticket.status = TicketStatus.waiting_customer
        return "manager", "ticket.reply_sent"
    if ticket.status == TicketStatus.waiting_customer:
        ticket.status = TicketStatus.in_progress
    return "user", "ticket.customer_reply_sent"


def validate_assignee(target: Actor | None) -> None:
    # Preserve the existing optional-target policy; persistence checks references.
    if target and (target.role not in {UserRole.manager, UserRole.admin} or not target.is_active):
        raise InvalidOperation("Assignee must be an active manager")


def ticket_changes(ticket: TicketRecord, updates: dict) -> dict:
    def audit_value(value):
        return value.value if isinstance(value, TicketStatus) else (str(value) if value is not None else None)

    return {key: {"from": audit_value(getattr(ticket, key)), "to": audit_value(value)}
            for key, value in updates.items() if getattr(ticket, key) != value}


def faq_changes(faq: FAQRecord, content: FAQContent) -> dict:
    """Audit field names and publication state, never article bodies."""
    fields = ("question", "answer", "category", "is_published")
    changed = sorted(key for key in fields if getattr(faq, key) != getattr(content, key))
    if not changed:
        return {}
    details = {"changed_fields": changed}
    if "is_published" in changed:
        details["is_published"] = {"from": faq.is_published, "to": content.is_published}
    return details


def faq_tokens(query: str) -> list[str]:
    """Keep first-seen unique search tokens; ranking uses at most eight."""
    return list(dict.fromkeys(re.findall(r"[\w-]{3,}", query.lower())))[:8]


def rank_faqs(candidates: list[FAQRecord], tokens: list[str]) -> list[FAQRecord]:
    """Stable ranking preserves candidate order on equal scores."""
    return sorted(candidates, key=lambda item: sum(
        token in f"{item.question} {item.answer} {item.category}".lower() for token in tokens
    ), reverse=True)[:6]
