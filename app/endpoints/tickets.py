"""HTTP ticket creation, listing and message endpoints."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends

from app.dependencies import get_ticket_service
from app.domain.records import Account
from app.endpoints.errors import support_errors
from app.schemas.chat import ChatInput
from app.schemas.tickets import MessageOut, TicketCreate, TicketOut
from app.security.csrf import require_csrf
from app.security.permissions import current_user
from app.services.tickets import TicketService

router = APIRouter(prefix="/api/tickets", tags=["tickets"])


@router.get("", response_model=list[TicketOut])
def customer_tickets(
    service: Annotated[TicketService, Depends(get_ticket_service)],
    user: Annotated[Account, Depends(current_user)],
):
    """List the current customer’s bounded ticket history."""
    return service.for_customer(user.actor())


@router.get("/{ticket_id}/messages", response_model=list[MessageOut])
def ticket_messages(
    ticket_id: uuid.UUID,
    service: Annotated[TicketService, Depends(get_ticket_service)],
    user: Annotated[Account, Depends(current_user)],
):
    """Read a case conversation after application-level ownership checks."""
    with support_errors():
        messages = service.messages(user.actor(), ticket_id)
        return [MessageOut.for_viewer(message, user.id) for message in messages]


@router.post(
    "/{ticket_id}/messages",
    response_model=MessageOut,
    status_code=201,
    dependencies=[Depends(require_csrf)],
)
def add_ticket_message(
    ticket_id: uuid.UUID,
    data: ChatInput,
    service: Annotated[TicketService, Depends(get_ticket_service)],
    user: Annotated[Account, Depends(current_user)],
):
    """Submit a reply through the ticket transition and audit use case."""
    with support_errors():
        reply = service.reply(user.actor(), ticket_id, data.message)
        return MessageOut.for_viewer(reply, user.id)


@router.post(
    "", response_model=TicketOut, status_code=201, dependencies=[Depends(require_csrf)]
)
def create_ticket(
    data: TicketCreate,
    service: Annotated[TicketService, Depends(get_ticket_service)],
    user: Annotated[Account, Depends(current_user)],
):
    """Create a case and its initial conversation atomically."""
    with support_errors():
        return service.create(user.actor(), data.subject, data.message)
