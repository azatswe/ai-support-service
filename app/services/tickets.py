"""Use cases own the transaction; all messages, state changes and audits commit together."""

from uuid import UUID

from app.domain import (
    CREATED_TICKET_ANSWER,
    Actor,
    InvalidOperation,
    MessageRecord,
    NotFound,
    TicketRecord,
    TicketStatus,
    apply_reply,
    require_ticket_access,
    ticket_changes,
    validate_assignee,
)
from app.services.ports.support import SupportWork
from app.services.transaction import transaction


class TicketService:
    """Coordinate ticket access, replies, assignment and audit within one work unit."""

    def __init__(self, work: SupportWork):
        self.work = work

    def for_customer(self, actor: Actor) -> list[TicketRecord]:
        """List recent tickets belonging to the supplied actor."""
        return self.work.tickets.for_customer(actor.id)

    def for_manager(self, status: TicketStatus | None) -> list[TicketRecord]:
        """List tickets for an already authorized support caller."""
        return self.work.tickets.for_manager(status)

    def messages(self, actor: Actor, ticket_id: UUID) -> list[MessageRecord]:
        """Check ticket access before reading its bounded message history."""
        require_ticket_access(actor, self.work.tickets.get(ticket_id))
        return self.work.messages.for_ticket(ticket_id)

    def reply(self, actor: Actor, ticket_id: UUID, message: str) -> MessageRecord:
        """Apply reply-driven status changes and persist the message with its audit."""
        with transaction(self.work):
            ticket = require_ticket_access(actor, self.work.tickets.get(ticket_id))
            previous_status, previous_assignee = ticket.status, ticket.assignee_id
            role, action = apply_reply(ticket, actor)
            message_id = self.work.messages.add(
                ticket.id, ticket.customer_id, role, message, ticket.id,
                staff_author_id=actor.id if role == "manager" else None,
            )
            fields = set()
            if ticket.status != previous_status:
                fields.add("status")
            if ticket.assignee_id != previous_assignee:
                fields.add("assignee_id")
            self.work.tickets.save(ticket, fields)
            self.work.audit(actor, action, "ticket", ticket.id)
        return self.work.messages.refreshed(message_id)

    def create(self, actor: Actor, subject: str, message: str) -> TicketRecord:
        """Create a ticket, initial exchange and audit as one operation."""
        with transaction(self.work):
            ticket = self.work.tickets.create(actor.id, subject.strip())
            self.work.audit(
                actor, "ticket.created", "ticket", ticket.id, {"source": "ticket_form"}
            )
            self.work.messages.add(ticket.id, actor.id, "user", message, ticket.id)
            self.work.messages.add(
                ticket.id, actor.id, "assistant", CREATED_TICKET_ANSWER, ticket.id
            )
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
                validate_assignee(
                    self.work.actor(updates["assignee_id"])
                    if updates["assignee_id"]
                    else None
                )
            changes = ticket_changes(ticket, updates)
            for key, value in updates.items():
                setattr(ticket, key, value)
            self.work.tickets.save(ticket, set(updates))
            if changes:
                self.work.audit(actor, "ticket.updated", "ticket", ticket.id, changes)
        return self.work.tickets.refreshed(ticket.id)
