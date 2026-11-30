import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit import record_audit
from app.database import get_db
from app.models import FAQ, Ticket, TicketStatus, User, UserRole
from app.schemas import FAQInput, FAQOut, TicketOut, TicketUpdate
from app.security import manager_permission, require_csrf

router = APIRouter(prefix="/api/manager", tags=["manager"])


@router.get("/tickets", response_model=list[TicketOut])
def manager_tickets(db: Annotated[Session, Depends(get_db)], _: Annotated[User, Depends(manager_permission("can_manage_tickets"))], status_filter: TicketStatus | None = None):
    query = select(Ticket).order_by(Ticket.updated_at.desc()).limit(300)
    if status_filter:
        query = query.where(Ticket.status == status_filter)
    return db.scalars(query).all()


@router.patch("/tickets/{ticket_id}", response_model=TicketOut, dependencies=[Depends(require_csrf)])
def update_ticket(ticket_id: uuid.UUID, data: TicketUpdate, db: Annotated[Session, Depends(get_db)], actor: Annotated[User, Depends(manager_permission("can_manage_tickets"))]):
    ticket = db.get(Ticket, ticket_id)
    if not ticket:
        raise HTTPException(status_code=404, detail="Ticket not found")
    updates = data.model_dump(exclude_unset=True)
    if not updates:
        raise HTTPException(status_code=422, detail="At least one field is required")
    if "assignee_id" in updates:
        target = db.get(User, updates["assignee_id"]) if updates["assignee_id"] else None
        if target and (target.role not in {UserRole.manager, UserRole.admin} or not target.is_active):
            raise HTTPException(status_code=422, detail="Assignee must be an active manager")
    changes = {key: {"from": getattr(ticket, key).value if isinstance(getattr(ticket, key), TicketStatus) else (str(getattr(ticket, key)) if getattr(ticket, key) is not None else None), "to": value.value if isinstance(value, TicketStatus) else (str(value) if value is not None else None)} for key, value in updates.items() if getattr(ticket, key) != value}
    for key, value in updates.items():
        setattr(ticket, key, value)
    if changes:
        record_audit(db, actor, "ticket.updated", "ticket", ticket.id, changes)
    db.commit()
    db.refresh(ticket)
    return ticket


@router.get("/faqs", response_model=list[FAQOut])
def manager_faqs(db: Annotated[Session, Depends(get_db)], _: Annotated[User, Depends(manager_permission("can_manage_help_center"))]):
    return db.scalars(select(FAQ).order_by(FAQ.created_at.desc()).limit(500)).all()


@router.post("/faqs", response_model=FAQOut, status_code=201, dependencies=[Depends(require_csrf)])
def create_faq(data: FAQInput, db: Annotated[Session, Depends(get_db)], actor: Annotated[User, Depends(manager_permission("can_manage_help_center"))]):
    faq = FAQ(**data.model_dump())
    db.add(faq)
    db.flush()
    record_audit(db, actor, "faq.created", "faq", faq.id, {"is_published": faq.is_published})
    db.commit()
    db.refresh(faq)
    return faq


@router.put("/faqs/{faq_id}", response_model=FAQOut, dependencies=[Depends(require_csrf)])
def edit_faq(faq_id: uuid.UUID, data: FAQInput, db: Annotated[Session, Depends(get_db)], actor: Annotated[User, Depends(manager_permission("can_manage_help_center"))]):
    faq = db.get(FAQ, faq_id)
    if not faq:
        raise HTTPException(status_code=404, detail="FAQ not found")
    updates = data.model_dump()
    changes = {key: {"from": getattr(faq, key), "to": value} for key, value in updates.items() if getattr(faq, key) != value}
    for key, value in updates.items():
        setattr(faq, key, value)
    if changes:
        # Log changed field names and publication state, not article contents.
        safe_changes = {key: values for key, values in changes.items() if key == "is_published"}
        record_audit(db, actor, "faq.updated", "faq", faq.id, {"changed_fields": sorted(changes), **safe_changes})
    db.commit()
    db.refresh(faq)
    return faq
