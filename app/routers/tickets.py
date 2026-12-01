import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit import record_audit
from app.database import get_db
from app.models import ChatMessage, Ticket, TicketStatus, User, UserRole
from app.schemas import ChatInput, MessageOut, TicketCreate, TicketOut
from app.security import current_user, require_csrf

router = APIRouter(prefix="/api/tickets", tags=["tickets"])


def accessible_ticket(ticket_id: uuid.UUID, db: Session, user: User) -> Ticket:
    ticket = db.get(Ticket, ticket_id)
    can_manage = user.role == UserRole.admin or (user.role == UserRole.manager and user.can_manage_tickets)
    if user.role == UserRole.manager and not can_manage:
        raise HTTPException(status_code=403, detail="Ticket management permission is required")
    if not ticket or (not can_manage and ticket.customer_id != user.id):
        raise HTTPException(status_code=404, detail="Ticket not found")
    return ticket


@router.get("", response_model=list[TicketOut])
def customer_tickets(db: Annotated[Session, Depends(get_db)], user: Annotated[User, Depends(current_user)]):
    return db.scalars(select(Ticket).where(Ticket.customer_id == user.id).order_by(Ticket.updated_at.desc()).limit(100)).all()


@router.get("/{ticket_id}/messages", response_model=list[MessageOut])
def ticket_messages(ticket_id: uuid.UUID, db: Annotated[Session, Depends(get_db)], user: Annotated[User, Depends(current_user)]):
    accessible_ticket(ticket_id, db, user)
    query = select(ChatMessage).where(ChatMessage.ticket_id == ticket_id).order_by(ChatMessage.created_at, ChatMessage.id).limit(500)
    return db.scalars(query).all()


@router.post("/{ticket_id}/messages", response_model=MessageOut, status_code=201, dependencies=[Depends(require_csrf)])
def add_ticket_message(ticket_id: uuid.UUID, data: ChatInput, db: Annotated[Session, Depends(get_db)], user: Annotated[User, Depends(current_user)]):
    ticket = accessible_ticket(ticket_id, db, user)
    if ticket.status == TicketStatus.resolved:
        raise HTTPException(status_code=409, detail="This ticket is resolved")
    is_support = user.role in {UserRole.manager, UserRole.admin}
    message = ChatMessage(thread_id=ticket.id, customer_id=ticket.customer_id, ticket_id=ticket.id, role="manager" if is_support else "user", content=data.message)
    db.add(message)
    if is_support:
        ticket.assignee_id = user.id
        ticket.status = TicketStatus.waiting_customer
        record_audit(db, user, "ticket.reply_sent", "ticket", ticket.id)
    else:
        record_audit(db, user, "ticket.customer_reply_sent", "ticket", ticket.id)
        if ticket.status == TicketStatus.waiting_customer:
            ticket.status = TicketStatus.in_progress
    db.commit()
    db.refresh(message)
    return message


@router.post("", response_model=TicketOut, status_code=201, dependencies=[Depends(require_csrf)])
def create_ticket(data: TicketCreate, db: Annotated[Session, Depends(get_db)], user: Annotated[User, Depends(current_user)]):
    ticket = Ticket(customer_id=user.id, subject=data.subject.strip(), status=TicketStatus.open)
    db.add(ticket)
    db.flush()
    record_audit(db, user, "ticket.created", "ticket", ticket.id, {"source": "ticket_form"})
    db.add_all([ChatMessage(thread_id=ticket.id, customer_id=user.id, ticket_id=ticket.id, role="user", content=data.message), ChatMessage(thread_id=ticket.id, customer_id=user.id, ticket_id=ticket.id, role="assistant", content="Обращение создано. Менеджер ответит в ближайшее время.")])
    db.commit()
    db.refresh(ticket)
    return ticket
