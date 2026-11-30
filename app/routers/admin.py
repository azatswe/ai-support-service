import csv
import io
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from pydantic import ValidationError
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.audit import record_audit
from app.database import get_db
from app.models import AuditEvent, FAQ, Ticket, TicketStatus, User, UserRole
from app.schemas import AdminUserOut, AuditEventOut, FAQImportOut, FAQInput, ManagerCreate, ManagerTicketStats, ManagerUpdate, UserStatusUpdate
from app.security import admin_only, hash_password, require_csrf

router = APIRouter(prefix="/api/admin", tags=["admin"])
MAX_CSV_BYTES = 48 * 1024
MAX_CSV_ROWS = 300


@router.get("/users", response_model=list[AdminUserOut])
def list_users(
    _: Annotated[User, Depends(admin_only)],
    db: Annotated[Session, Depends(get_db)],
    search: Annotated[str | None, Query(max_length=120)] = None,
    limit: Annotated[int, Query(ge=1, le=250)] = 100,
):
    query = select(User).order_by(User.created_at.desc()).limit(limit)
    if search and search.strip():
        term = f"%{search.strip()}%"
        query = query.where(or_(User.name.ilike(term), User.email.ilike(term), User.telegram_username.ilike(term)))
    return db.scalars(query).all()


@router.get("/analytics/managers", response_model=list[ManagerTicketStats])
def manager_analytics(_: Annotated[User, Depends(admin_only)], db: Annotated[Session, Depends(get_db)]):
    managers = db.scalars(select(User).where(User.role == UserRole.manager).order_by(User.name)).all()
    rows = db.execute(
        select(Ticket.assignee_id, Ticket.status, func.count(Ticket.id))
        .where(Ticket.assignee_id.is_not(None))
        .group_by(Ticket.assignee_id, Ticket.status)
    ).all()
    counts: dict[uuid.UUID, dict[str, int]] = {}
    for manager_id, ticket_status, count in rows:
        counts.setdefault(manager_id, {})[ticket_status.value] = count
    result = []
    for manager in managers:
        bucket = counts.get(manager.id, {})
        result.append(ManagerTicketStats(
            manager_id=manager.id, manager_name=manager.name, email=manager.email,
            total=sum(bucket.values()), open=bucket.get(TicketStatus.open.value, 0),
            in_progress=bucket.get(TicketStatus.in_progress.value, 0),
            waiting_customer=bucket.get(TicketStatus.waiting_customer.value, 0),
            resolved=bucket.get(TicketStatus.resolved.value, 0),
        ))
    return result


@router.get("/audit", response_model=list[AuditEventOut])
def audit_history(
    _: Annotated[User, Depends(admin_only)],
    db: Annotated[Session, Depends(get_db)],
    limit: Annotated[int, Query(ge=1, le=250)] = 100,
    before: uuid.UUID | None = None,
):
    query = select(AuditEvent).order_by(AuditEvent.created_at.desc(), AuditEvent.id.desc()).limit(limit)
    if before:
        cursor = db.get(AuditEvent, before)
        if cursor:
            query = query.where((AuditEvent.created_at < cursor.created_at) | ((AuditEvent.created_at == cursor.created_at) & (AuditEvent.id < cursor.id)))
    return db.scalars(query).all()


@router.post("/managers", response_model=AdminUserOut, status_code=status.HTTP_201_CREATED, dependencies=[Depends(require_csrf)])
def create_manager(
    data: ManagerCreate,
    actor: Annotated[User, Depends(admin_only)],
    db: Annotated[Session, Depends(get_db)],
):
    name = data.name.strip()
    if not name:
        raise HTTPException(status_code=422, detail="Name cannot be blank")
    user = User(
        email=str(data.email).strip().lower(),
        name=name,
        password_hash=hash_password(data.password),
        role=UserRole.manager,
        can_manage_tickets=data.can_manage_tickets,
        can_manage_help_center=data.can_manage_help_center,
    )
    db.add(user)
    try:
        db.flush()
        record_audit(db, actor, "manager.created", "user", user.id, {"permissions": {"tickets": user.can_manage_tickets, "help_center": user.can_manage_help_center}})
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="An account with this email already exists") from None
    db.refresh(user)
    return user


@router.patch("/managers/{user_id}", response_model=AdminUserOut, dependencies=[Depends(require_csrf)])
def update_manager(
    user_id: uuid.UUID,
    data: ManagerUpdate,
    actor: Annotated[User, Depends(admin_only)],
    db: Annotated[Session, Depends(get_db)],
):
    manager = db.get(User, user_id)
    if not manager or manager.role != UserRole.manager:
        raise HTTPException(status_code=404, detail="Manager not found")
    updates = data.model_dump(exclude_unset=True)
    if not updates:
        raise HTTPException(status_code=422, detail="At least one field is required")
    changes = {field: {"from": getattr(manager, field), "to": value} for field, value in updates.items() if getattr(manager, field) != value}
    for field, value in updates.items():
        setattr(manager, field, value)
    if changes:
        record_audit(db, actor, "manager.updated", "user", manager.id, changes)
    db.commit()
    db.refresh(manager)
    return manager


@router.patch("/users/{user_id}", response_model=AdminUserOut, dependencies=[Depends(require_csrf)])
def update_customer_status(
    user_id: uuid.UUID,
    data: UserStatusUpdate,
    actor: Annotated[User, Depends(admin_only)],
    db: Annotated[Session, Depends(get_db)],
):
    user = db.get(User, user_id)
    if not user or user.role != UserRole.customer:
        raise HTTPException(status_code=404, detail="Customer not found")
    previous = user.is_active
    user.is_active = data.is_active
    if previous != data.is_active:
        record_audit(db, actor, "customer.status_changed", "user", user.id, {"is_active": {"from": previous, "to": data.is_active}})
    db.commit()
    db.refresh(user)
    return user


async def _read_csv_body(request: Request) -> bytes:
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > MAX_CSV_BYTES:
            raise HTTPException(status_code=413, detail="CSV file exceeds 48 KiB")
    return bytes(body)


@router.post("/help-center/import", response_model=FAQImportOut, dependencies=[Depends(require_csrf)])
async def import_help_center_csv(
    request: Request,
    actor: Annotated[User, Depends(admin_only)],
    db: Annotated[Session, Depends(get_db)],
):
    content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if content_type != "text/csv":
        raise HTTPException(status_code=415, detail="Upload a CSV file")
    try:
        text = (await _read_csv_body(request)).decode("utf-8-sig")
        reader = csv.DictReader(io.StringIO(text, newline=""), strict=True)
        headers = reader.fieldnames or []
        required_headers = {"question", "answer", "category"}
        allowed_headers = required_headers | {"is_published"}
        if len(headers) != len(set(headers)) or not required_headers.issubset(headers) or not set(headers).issubset(allowed_headers):
            raise HTTPException(status_code=422, detail="CSV headers must be question, answer, category, and optional is_published")
        rows = list(reader)
    except UnicodeDecodeError:
        raise HTTPException(status_code=422, detail="CSV must use UTF-8 encoding") from None
    except csv.Error:
        raise HTTPException(status_code=422, detail="CSV file is malformed") from None

    if not rows:
        raise HTTPException(status_code=422, detail="CSV contains no rows")
    if len(rows) > MAX_CSV_ROWS:
        raise HTTPException(status_code=413, detail=f"CSV may contain at most {MAX_CSV_ROWS} rows")

    candidates: list[FAQ] = []
    seen: set[tuple[str, str]] = set()
    skipped_duplicates = 0
    for row_number, row in enumerate(rows, start=2):
        if None in row or any(row.get(key) is None for key in required_headers):
            raise HTTPException(status_code=422, detail=f"Invalid columns on CSV row {row_number}")
        raw_published = (row.get("is_published") or "true").strip().lower()
        if raw_published not in {"true", "false", "1", "0", "yes", "no"}:
            raise HTTPException(status_code=422, detail=f"Invalid is_published value on CSV row {row_number}")
        try:
            item = FAQInput.model_validate({
                "question": row["question"].strip(),
                "answer": row["answer"].strip(),
                "category": row["category"].strip(),
                "is_published": raw_published in {"true", "1", "yes"},
            })
        except ValidationError:
            raise HTTPException(status_code=422, detail=f"Invalid FAQ data on CSV row {row_number}") from None
        key = (item.question.casefold(), item.category.casefold())
        exists = db.scalar(select(FAQ.id).where(func.lower(FAQ.question) == item.question.lower(), func.lower(FAQ.category) == item.category.lower()).limit(1))
        if key in seen or exists:
            skipped_duplicates += 1
            continue
        seen.add(key)
        candidates.append(FAQ(**item.model_dump()))

    db.add_all(candidates)
    record_audit(db, actor, "help_center.imported", "faq", details={"created": len(candidates), "skipped_duplicates": skipped_duplicates})
    db.commit()
    return FAQImportOut(created=len(candidates), skipped_duplicates=skipped_duplicates)
