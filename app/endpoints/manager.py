"""Manager HTTP routes for ticket and knowledge-base services."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends

from app.dependencies import get_faq_service, get_ticket_service
from app.domain import FAQContent, TicketStatus
from app.domain.records import Account
from app.endpoints.errors import support_errors
from app.schemas.faq import FAQInput, FAQOut
from app.schemas.tickets import TicketOut, TicketUpdate
from app.security.csrf import require_csrf
from app.security.permissions import manager_permission
from app.services.faq import FAQService
from app.services.tickets import TicketService

router = APIRouter(prefix="/api/manager", tags=["manager"])


@router.get("/tickets", response_model=list[TicketOut])
def manager_tickets(
    service: Annotated[TicketService, Depends(get_ticket_service)],
    _: Annotated[Account, Depends(manager_permission("can_manage_tickets"))],
    status_filter: TicketStatus | None = None,
):
    """List support cases for a caller with ticket-management permission."""
    return service.for_manager(status_filter)


@router.patch(
    "/tickets/{ticket_id}",
    response_model=TicketOut,
    dependencies=[Depends(require_csrf)],
)
def update_ticket(
    ticket_id: uuid.UUID,
    data: TicketUpdate,
    service: Annotated[TicketService, Depends(get_ticket_service)],
    actor: Annotated[Account, Depends(manager_permission("can_manage_tickets"))],
):
    """Apply a validated case update for authorized support staff."""
    with support_errors():
        return service.update(
            actor.actor(), ticket_id, data.model_dump(exclude_unset=True)
        )


@router.get("/faqs", response_model=list[FAQOut])
def manager_faqs(
    service: Annotated[FAQService, Depends(get_faq_service)],
    _: Annotated[Account, Depends(manager_permission("can_manage_help_center"))],
):
    """List articles for a caller with help-center permission."""
    return service.for_manager()


@router.post(
    "/faqs",
    response_model=FAQOut,
    status_code=201,
    dependencies=[Depends(require_csrf)],
)
def create_faq(
    data: FAQInput,
    service: Annotated[FAQService, Depends(get_faq_service)],
    actor: Annotated[Account, Depends(manager_permission("can_manage_help_center"))],
):
    """Publish a validated article through the audited FAQ use case."""
    with support_errors():
        return service.create(actor.actor(), FAQContent(**data.model_dump()))


@router.put(
    "/faqs/{faq_id}", response_model=FAQOut, dependencies=[Depends(require_csrf)]
)
def edit_faq(
    faq_id: uuid.UUID,
    data: FAQInput,
    service: Annotated[FAQService, Depends(get_faq_service)],
    actor: Annotated[Account, Depends(manager_permission("can_manage_help_center"))],
):
    """Replace validated article content through the audited FAQ use case."""
    with support_errors():
        return service.edit(actor.actor(), faq_id, FAQContent(**data.model_dump()))
