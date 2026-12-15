"""Framework-independent snapshots exchanged by use cases and adapters."""

from dataclasses import dataclass, field
from datetime import datetime
from uuid import UUID

from app.domain.types import TicketStatus, UserRole


@dataclass(frozen=True)
class Actor:
    """Minimal trusted identity required by support authorization policies."""

    id: UUID
    name: str
    role: UserRole
    can_manage_tickets: bool = False
    is_active: bool = True


@dataclass
class TicketRecord:
    """Mutable ticket snapshot; adapters persist only explicitly owned fields."""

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
    """Detached conversation message snapshot."""

    id: UUID
    thread_id: UUID
    customer_id: UUID
    ticket_id: UUID | None
    role: str
    content: str
    created_at: datetime
    staff_author_id: UUID | None

    def is_mine(self, viewer_id: UUID) -> bool:
        if self.role == "user":
            return self.customer_id == viewer_id
        return self.role == "manager" and self.staff_author_id == viewer_id


@dataclass(frozen=True)
class FAQRecord:
    """Detached article snapshot used by search, ranking and responses."""

    id: UUID
    question: str
    answer: str
    category: str
    is_published: bool


@dataclass(frozen=True)
class FAQContent:
    """Validated article content supplied to publication and import use cases."""

    question: str
    answer: str
    category: str
    is_published: bool


@dataclass(frozen=True)
class ChatResult:
    """Answer and escalation result returned by a chat use case."""

    thread_id: UUID
    answer: str
    ticket_id: UUID | None
    escalated: bool


@dataclass(frozen=True)
class Account:
    """Internal account snapshot; HTTP adapters must select public fields."""

    id: UUID
    email: str
    name: str
    telegram_username: str | None
    password_hash: str = field(repr=False)
    role: UserRole
    is_active: bool
    can_manage_tickets: bool
    can_manage_help_center: bool
    mfa_enabled: bool
    mfa_secret_encrypted: str | None = field(repr=False)
    mfa_recovery_hashes: str | None = field(repr=False)
    mfa_last_counter: int | None
    created_at: datetime

    def actor(self) -> Actor:
        """Return the minimal identity used by support policies and auditing."""
        return Actor(
            self.id, self.name, self.role, self.can_manage_tickets, self.is_active
        )


@dataclass(frozen=True)
class AuditRecord:
    """Detached audit-history row."""

    id: UUID
    actor_id: UUID | None
    actor_name: str
    action: str
    target_type: str
    target_id: str | None
    details: dict
    created_at: datetime
