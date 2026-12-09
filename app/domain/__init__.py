"""Public domain vocabulary; no runtime configuration or adapters."""

from app.domain.errors import (
    Conflict,
    InvalidOperation,
    NotFound,
    PermissionDenied,
    SupportError,
)
from app.domain.policies import (
    ACTIVE_TICKET_STATUSES,
    CREATED_TICKET_ANSWER,
    EXISTING_TICKET_ANSWER,
    MANAGER_ANSWER,
    UNKNOWN_ANSWER,
    ChatIntent,
    apply_reply,
    faq_changes,
    faq_tokens,
    rank_faqs,
    require_ticket_access,
    ticket_changes,
    validate_assignee,
)
from app.domain.records import (
    Actor,
    ChatResult,
    FAQContent,
    FAQRecord,
    MessageRecord,
    TicketRecord,
)
from app.domain.types import TicketStatus, UserRole

__all__ = [
    "UserRole",
    "TicketStatus",
    "Actor",
    "TicketRecord",
    "MessageRecord",
    "FAQRecord",
    "FAQContent",
    "ChatResult",
    "SupportError",
    "NotFound",
    "PermissionDenied",
    "Conflict",
    "InvalidOperation",
    "ACTIVE_TICKET_STATUSES",
    "MANAGER_ANSWER",
    "EXISTING_TICKET_ANSWER",
    "UNKNOWN_ANSWER",
    "CREATED_TICKET_ANSWER",
    "ChatIntent",
    "require_ticket_access",
    "apply_reply",
    "validate_assignee",
    "ticket_changes",
    "faq_changes",
    "faq_tokens",
    "rank_faqs",
]
