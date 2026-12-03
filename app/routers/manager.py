import uuid
from typing import Annotated

from fastapi import APIRouter, Depends

from app.application import FAQService, TicketService
from app.dependencies import get_faq_service, get_ticket_service
from app.domain import FAQContent, TicketStatus
from app.models import User
from app.repositories import actor_record
from app.routers.errors import support_errors
from app.schemas import FAQInput, FAQOut, TicketOut, TicketUpdate
from app.security import manager_permission, require_csrf

router = APIRouter(prefix="/api/manager", tags=["manager"])


@router.get("/tickets", response_model=list[TicketOut])
def manager_tickets(service: Annotated[TicketService, Depends(get_ticket_service)], _: Annotated[User, Depends(manager_permission("can_manage_tickets"))], status_filter: TicketStatus | None = None):
    return service.for_manager(status_filter)


@router.patch("/tickets/{ticket_id}", response_model=TicketOut, dependencies=[Depends(require_csrf)])
def update_ticket(ticket_id: uuid.UUID, data: TicketUpdate, service: Annotated[TicketService, Depends(get_ticket_service)], actor: Annotated[User, Depends(manager_permission("can_manage_tickets"))]):
    with support_errors():
        return service.update(actor_record(actor), ticket_id, data.model_dump(exclude_unset=True))


@router.get("/faqs", response_model=list[FAQOut])
def manager_faqs(service: Annotated[FAQService, Depends(get_faq_service)], _: Annotated[User, Depends(manager_permission("can_manage_help_center"))]):
    return service.for_manager()


@router.post("/faqs", response_model=FAQOut, status_code=201, dependencies=[Depends(require_csrf)])
def create_faq(data: FAQInput, service: Annotated[FAQService, Depends(get_faq_service)], actor: Annotated[User, Depends(manager_permission("can_manage_help_center"))]):
    with support_errors():
        return service.create(actor_record(actor), FAQContent(**data.model_dump()))


@router.put("/faqs/{faq_id}", response_model=FAQOut, dependencies=[Depends(require_csrf)])
def edit_faq(faq_id: uuid.UUID, data: FAQInput, service: Annotated[FAQService, Depends(get_faq_service)], actor: Annotated[User, Depends(manager_permission("can_manage_help_center"))]):
    with support_errors():
        return service.edit(actor_record(actor), faq_id, FAQContent(**data.model_dump()))
