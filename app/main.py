import logging
import uuid
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.ai import answer_question
from app.config import settings
from app.database import get_db
from app.models import ChatMessage, FAQ, Ticket, TicketStatus, User, UserRole
from app.schemas import ChatInput, ChatOut, FAQInput, FAQOut, LoginInput, MessageOut, TicketCreate, TicketOut, TicketUpdate, UserCreate, UserOut
from app.security import CSRF_COOKIE, SESSION_COOKIE, create_session, csrf_token, current_user, hash_password, manager_only, require_csrf, verify_password

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_: FastAPI):
    yield


app = FastAPI(title=settings.app_name, version="1.0.0", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=settings.host_list)
app.add_middleware(CORSMiddleware, allow_origins=settings.origin_list, allow_credentials=True, allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE"], allow_headers=["Content-Type", "X-CSRF-Token"])


@app.middleware("http")
async def response_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response


@app.get("/api/health")
def health():
    return {"status": "ok"}


def set_session(response: Response, user: User) -> None:
    response.set_cookie(SESSION_COOKIE, create_session(user), httponly=True, secure=settings.cookie_secure, samesite="strict", path="/", domain=settings.cookie_domain or None, max_age=8 * 60 * 60)


@app.get("/api/auth/csrf")
def issue_csrf(response: Response):
    token = csrf_token()
    response.set_cookie(CSRF_COOKIE, token, httponly=False, secure=settings.cookie_secure, samesite="strict", path="/", domain=settings.cookie_domain or None, max_age=8 * 60 * 60)
    return {"csrf_token": token}


@app.post("/api/auth/register", response_model=UserOut, status_code=201, dependencies=[Depends(require_csrf)])
def register(data: UserCreate, response: Response, db: Session = Depends(get_db)):
    email = str(data.email).strip().lower()
    name = data.name.strip()
    if not name:
        raise HTTPException(status_code=422, detail="Name cannot be blank")
    user = User(email=email, name=name, password_hash=hash_password(data.password), role=UserRole.customer)
    db.add(user)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="Email already registered") from None
    db.refresh(user)
    set_session(response, user)
    return user


@app.post("/api/auth/login", response_model=UserOut, dependencies=[Depends(require_csrf)])
def login(data: LoginInput, response: Response, db: Session = Depends(get_db)):
    email = str(data.email).strip().lower()
    user = db.scalar(select(User).where(User.email == email))
    if not user or not user.is_active or not verify_password(data.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Invalid email or password")
    set_session(response, user)
    return user


@app.post("/api/auth/logout", dependencies=[Depends(require_csrf)])
def logout(response: Response):
    response.delete_cookie(SESSION_COOKIE, path="/", domain=settings.cookie_domain or None, secure=settings.cookie_secure, httponly=True, samesite="strict")
    response.delete_cookie(CSRF_COOKIE, path="/", domain=settings.cookie_domain or None, secure=settings.cookie_secure, samesite="strict")
    return {"ok": True}


@app.get("/api/auth/me", response_model=UserOut)
def me(user: User = Depends(current_user)):
    return user


@app.get("/api/faq", response_model=list[FAQOut])
def list_faq(db: Session = Depends(get_db)):
    return db.scalars(select(FAQ).where(FAQ.is_published.is_(True)).order_by(FAQ.category, FAQ.question).limit(200)).all()


@app.post("/api/chat/messages", response_model=ChatOut, dependencies=[Depends(require_csrf)])
def chat(data: ChatInput, db: Session = Depends(get_db), user: User = Depends(current_user)):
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


@app.get("/api/tickets", response_model=list[TicketOut])
def customer_tickets(db: Session = Depends(get_db), user: User = Depends(current_user)):
    return db.scalars(select(Ticket).where(Ticket.customer_id == user.id).order_by(Ticket.updated_at.desc()).limit(100)).all()


def accessible_ticket(ticket_id: uuid.UUID, db: Session, user: User) -> Ticket:
    ticket = db.get(Ticket, ticket_id)
    if not ticket or (user.role != UserRole.manager and ticket.customer_id != user.id):
        raise HTTPException(status_code=404, detail="Ticket not found")
    return ticket


@app.get("/api/tickets/{ticket_id}/messages", response_model=list[MessageOut])
def ticket_messages(ticket_id: uuid.UUID, db: Session = Depends(get_db), user: User = Depends(current_user)):
    accessible_ticket(ticket_id, db, user)
    query = select(ChatMessage).where(ChatMessage.ticket_id == ticket_id).order_by(ChatMessage.created_at, ChatMessage.id).limit(500)
    return db.scalars(query).all()


@app.post("/api/tickets/{ticket_id}/messages", response_model=MessageOut, status_code=201, dependencies=[Depends(require_csrf)])
def add_ticket_message(ticket_id: uuid.UUID, data: ChatInput, db: Session = Depends(get_db), user: User = Depends(current_user)):
    ticket = accessible_ticket(ticket_id, db, user)
    if ticket.status == TicketStatus.resolved:
        raise HTTPException(status_code=409, detail="This ticket is resolved")
    message = ChatMessage(thread_id=ticket.id, customer_id=ticket.customer_id, ticket_id=ticket.id, role="manager" if user.role == UserRole.manager else "user", content=data.message)
    db.add(message)
    if user.role == UserRole.manager:
        ticket.assignee_id = user.id
        if ticket.status == TicketStatus.open:
            ticket.status = TicketStatus.in_progress
    db.commit()
    db.refresh(message)
    return message


@app.post("/api/tickets", response_model=TicketOut, status_code=201, dependencies=[Depends(require_csrf)])
def create_ticket(data: TicketCreate, db: Session = Depends(get_db), user: User = Depends(current_user)):
    ticket = Ticket(customer_id=user.id, subject=data.subject.strip(), status=TicketStatus.open)
    db.add(ticket)
    db.flush()
    thread_id = ticket.id
    db.add_all([ChatMessage(thread_id=thread_id, customer_id=user.id, ticket_id=ticket.id, role="user", content=data.message), ChatMessage(thread_id=thread_id, customer_id=user.id, ticket_id=ticket.id, role="assistant", content="Обращение создано. Менеджер ответит в ближайшее время.")])
    db.commit()
    db.refresh(ticket)
    return ticket


@app.get("/api/manager/tickets", response_model=list[TicketOut])
def manager_tickets(status_filter: TicketStatus | None = None, db: Session = Depends(get_db), _: User = Depends(manager_only)):
    query = select(Ticket).order_by(Ticket.updated_at.desc()).limit(300)
    if status_filter:
        query = query.where(Ticket.status == status_filter)
    return db.scalars(query).all()


@app.patch("/api/manager/tickets/{ticket_id}", response_model=TicketOut, dependencies=[Depends(require_csrf)])
def update_ticket(ticket_id: uuid.UUID, data: TicketUpdate, db: Session = Depends(get_db), _: User = Depends(manager_only)):
    ticket = db.get(Ticket, ticket_id)
    if not ticket:
        raise HTTPException(status_code=404, detail="Ticket not found")
    updates = data.model_dump(exclude_unset=True)
    if not updates:
        raise HTTPException(status_code=422, detail="At least one field is required")
    if "assignee_id" in updates:
        target = db.get(User, updates["assignee_id"]) if updates["assignee_id"] else None
        if target and (target.role != UserRole.manager or not target.is_active):
            raise HTTPException(status_code=422, detail="Assignee must be an active manager")
    for key, value in updates.items():
        setattr(ticket, key, value)
    db.commit()
    db.refresh(ticket)
    return ticket


@app.get("/api/manager/faqs", response_model=list[FAQOut])
def manager_faqs(db: Session = Depends(get_db), _: User = Depends(manager_only)):
    return db.scalars(select(FAQ).order_by(FAQ.created_at.desc()).limit(500)).all()


@app.post("/api/manager/faqs", response_model=FAQOut, status_code=201, dependencies=[Depends(require_csrf)])
def create_faq(data: FAQInput, db: Session = Depends(get_db), _: User = Depends(manager_only)):
    faq = FAQ(**data.model_dump())
    db.add(faq)
    db.commit()
    db.refresh(faq)
    return faq


@app.put("/api/manager/faqs/{faq_id}", response_model=FAQOut, dependencies=[Depends(require_csrf)])
def edit_faq(faq_id: uuid.UUID, data: FAQInput, db: Session = Depends(get_db), _: User = Depends(manager_only)):
    faq = db.get(FAQ, faq_id)
    if not faq:
        raise HTTPException(status_code=404, detail="FAQ not found")
    for key, value in data.model_dump().items():
        setattr(faq, key, value)
    db.commit()
    db.refresh(faq)
    return faq
