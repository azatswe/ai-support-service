import uuid
from typing import Annotated

from fastapi import APIRouter, Depends

from app.application import TicketService
from app.dependencies import get_ticket_service
from app.models import User
from app.repositories import actor_record
from app.routers.errors import support_errors
from app.schemas import ChatInput, MessageOut, TicketCreate, TicketOut
from app.security import current_user, require_csrf

router = APIRouter(prefix="/api/tickets", tags=["tickets"])


@router.get("", response_model=list[TicketOut])
def customer_tickets(service: Annotated[TicketService, Depends(get_ticket_service)], user: Annotated[User, Depends(current_user)]):
    return service.for_customer(actor_record(user))


@router.get("/{ticket_id}/messages", response_model=list[MessageOut])
def ticket_messages(ticket_id: uuid.UUID, service: Annotated[TicketService, Depends(get_ticket_service)], user: Annotated[User, Depends(current_user)]):
    with support_errors():
        return service.messages(actor_record(user), ticket_id)


@router.post("/{ticket_id}/messages", response_model=MessageOut, status_code=201, dependencies=[Depends(require_csrf)])
def add_ticket_message(ticket_id: uuid.UUID, data: ChatInput, service: Annotated[TicketService, Depends(get_ticket_service)], user: Annotated[User, Depends(current_user)]):
    with support_errors():
        return service.reply(actor_record(user), ticket_id, data.message)


@router.post("", response_model=TicketOut, status_code=201, dependencies=[Depends(require_csrf)])
def create_ticket(data: TicketCreate, service: Annotated[TicketService, Depends(get_ticket_service)], user: Annotated[User, Depends(current_user)]):
    with support_errors():
        return service.create(actor_record(user), data.subject, data.message)
