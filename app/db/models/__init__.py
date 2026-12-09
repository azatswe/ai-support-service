"""Import mappings to register metadata and relationship targets."""

from app.db.models.audit import AuditEvent
from app.db.models.faq import FAQ
from app.db.models.tickets import ChatMessage, Ticket
from app.db.models.users import User
from app.domain.types import TicketStatus, UserRole

__all__ = [
    "User",
    "FAQ",
    "Ticket",
    "ChatMessage",
    "AuditEvent",
    "TicketStatus",
    "UserRole",
]
