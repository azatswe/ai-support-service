import uuid
from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai import answer_question
from app.audit import record_audit
from app.database import get_db
from app.models import ChatMessage, Ticket, TicketStatus, User
from app.schemas import ChatInput, ChatOut
from app.security import current_user, require_csrf

router = APIRouter(prefix="/api/chat", tags=["chat"])


@router.post("/messages", response_model=ChatOut, dependencies=[Depends(require_csrf)])
def chat(data: ChatInput, db: Annotated[Session, Depends(get_db)], user: Annotated[User, Depends(current_user)]):
    thread_id = data.thread_id or uuid.uuid4()
    text = data.message.lower()
    normalized_text = " ".join(text.split()).strip(" .!?")
    is_contact_request = normalized_text in {"хочу связаться с менеджером", "связаться с менеджером"}
    if is_contact_request:
        # Acquire the per-customer lock before writing messages (which take FK
        # locks on users), so concurrent clicks serialize without lock upgrades.
        db.execute(select(User.id).where(User.id == user.id).with_for_update())
    recent = []
    if data.thread_id:
        prior = db.scalars(select(ChatMessage).where(ChatMessage.customer_id == user.id, ChatMessage.thread_id == thread_id).order_by(ChatMessage.created_at.desc()).limit(8)).all()
        if not prior:
            raise HTTPException(status_code=404, detail="Conversation not found")
        recent = [{"role": "assistant" if item.role != "user" else "user", "content": item.content} for item in reversed(prior)]
    user_message = ChatMessage(thread_id=thread_id, customer_id=user.id, role="user", content=data.message)
    db.add(user_message)
    db.flush()
    wants_manager = is_contact_request or any(term in text for term in ("менеджер", "оператор", "специалист", "человек", "manager", "agent", "human"))
    ticket = None
    if wants_manager:
        answer = "Создал обращение и передал его команде поддержки. Менеджер ответит в ближайшее время."
    else:
        answer, needs_ticket = answer_question(data.message, db, recent)
        wants_manager = needs_ticket
    if wants_manager:
        if is_contact_request:
            ticket = db.scalar(
                select(Ticket)
                .where(
                    Ticket.customer_id == user.id,
                    Ticket.status.in_((TicketStatus.open, TicketStatus.in_progress, TicketStatus.waiting_customer)),
                )
                .order_by(Ticket.updated_at.desc(), Ticket.created_at.desc())
                .limit(1)
            )
            if ticket:
                answer = "У вас уже есть открытое обращение. Передал сообщение в него — менеджер ответит там же."
                ticket.updated_at = datetime.now(timezone.utc)
                record_audit(db, user, "ticket.customer_contacted", "ticket", ticket.id)
        if ticket is None:
            ticket = Ticket(customer_id=user.id, subject=data.message[:240].strip() or "Запрос поддержки", status=TicketStatus.open)
            db.add(ticket)
            db.flush()
            record_audit(db, user, "ticket.created", "ticket", ticket.id, {"source": "chat_escalation"})
        user_message.ticket_id = ticket.id
    db.add(ChatMessage(thread_id=thread_id, customer_id=user.id, role="assistant", content=answer, ticket_id=ticket.id if ticket else None))
    db.commit()
    return ChatOut(thread_id=thread_id, answer=answer, ticket_id=ticket.id if ticket else None, escalated=ticket is not None)
