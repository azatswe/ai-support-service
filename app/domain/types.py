"""Shared role and ticket-state value types."""

import enum


class UserRole(str, enum.Enum):
    """Persisted account roles shared by policies and transport schemas."""

    customer = "customer"
    manager = "manager"
    admin = "admin"


class TicketStatus(str, enum.Enum):
    """Persisted support-case lifecycle states."""

    open = "open"
    in_progress = "in_progress"
    waiting_customer = "waiting_customer"
    resolved = "resolved"
