import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai import answer_question
from app.database import get_db
from app.models import ChatMessage, Ticket, TicketStatus, User
from app.schemas import ChatInput, ChatOut
from app.security import current_user, require_csrf

router = APIRouter(prefix="/api/chat", tags=["chat"])


@router.post("/messages", response_model=ChatOut, dependencies=[Depends(require_csrf)])
def chat(data: ChatInput, db: Annotated[Session, Depends(get_db)], user: Annotated[User, Depends(current_user)]):
    thread_id = data.thread_id or uuid.uuid4()
    recent = []
    if data.thread_id:
        prior = db.scalars(select(ChatMessage).where(ChatMessage.customer_id == user.id, ChatMessage.thread_id == thread_id).order_by(ChatMessage.created_at.desc()).limit(8)).all()
        if not prior:
            raise HTTPException(status_code=404, detail="Conversation not found")
        recent = [{"role": "assistant" if item.role != "user" else "user", "content": item.content} for item in reversed(prior)]
    user_message = ChatMessage(thread_id=thread_id, customer_id=user.id, role="user", content=data.message)
    db.add(user_message)
    db.flush()
    text = data.message.lower()
    wants_manager = any(term in text for term in ("менеджер", "оператор", "специалист", "человек", "manager", "agent", "human"))
    ticket = None
    if wants_manager:
        answer = "Создал обращение и передал его команде поддержки. Менеджер ответит в ближайшее время."
    else:
        answer, needs_ticket = answer_question(data.message, db, recent)
        wants_manager = needs_ticket
    if wants_manager:
        ticket = Ticket(customer_id=user.id, subject=data.message[:240].strip() or "Запрос поддержки", status=TicketStatus.open)
        db.add(ticket)
        db.flush()
        user_message.ticket_id = ticket.id
    db.add(ChatMessage(thread_id=thread_id, customer_id=user.id, role="assistant", content=answer, ticket_id=ticket.id if ticket else None))
    db.commit()
    return ChatOut(thread_id=thread_id, answer=answer, ticket_id=ticket.id if ticket else None, escalated=ticket is not None)
