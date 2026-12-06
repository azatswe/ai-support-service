"""Administrator HTTP routes; application services own queries and transactions."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status

from app.dependencies import get_admin_service
from app.domain.records import Account
from app.endpoints.csv_input import _read_csv_body, parse_faq_csv
from app.endpoints.errors import support_errors
from app.schemas.admin import (
    AdminUserOut,
    AuditEventOut,
    FAQImportOut,
    ManagerCreate,
    ManagerTicketStats,
    ManagerUpdate,
    UserStatusUpdate,
)
from app.security.csrf import require_csrf
from app.security.permissions import admin_only
from app.services.admin import AdminService

router = APIRouter(prefix="/api/admin", tags=["admin"])


@router.get("/users", response_model=list[AdminUserOut])
def list_users(
    _: Annotated[Account, Depends(admin_only)],
    service: Annotated[AdminService, Depends(get_admin_service)],
    search: Annotated[str | None, Query(max_length=120)] = None,
    limit: Annotated[int, Query(ge=1, le=250)] = 100,
):
    """List accounts using the administrator search and result bound."""
    return service.users(search, limit)


@router.get("/analytics/managers", response_model=list[ManagerTicketStats])
def manager_analytics(
    _: Annotated[Account, Depends(admin_only)],
    service: Annotated[AdminService, Depends(get_admin_service)],
):
    """Return per-manager ticket counts for an authorized administrator."""
    return service.analytics()


@router.get("/audit", response_model=list[AuditEventOut])
def audit_history(
    _: Annotated[Account, Depends(admin_only)],
    service: Annotated[AdminService, Depends(get_admin_service)],
    limit: Annotated[int, Query(ge=1, le=250)] = 100,
    before: uuid.UUID | None = None,
):
    """Read a bounded audit page before an optional stable cursor."""
    return service.audit_history(limit, before)


@router.post(
    "/managers",
    response_model=AdminUserOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_csrf)],
)
def create_manager(
    data: ManagerCreate,
    actor: Annotated[Account, Depends(admin_only)],
    service: Annotated[AdminService, Depends(get_admin_service)],
):
    """Create a manager through the application transaction boundary."""
    with support_errors():
        return service.create_manager(actor.actor(), **data.model_dump())


@router.patch(
    "/managers/{user_id}",
    response_model=AdminUserOut,
    dependencies=[Depends(require_csrf)],
)
def update_manager(
    user_id: uuid.UUID,
    data: ManagerUpdate,
    actor: Annotated[Account, Depends(admin_only)],
    service: Annotated[AdminService, Depends(get_admin_service)],
):
    """Apply explicit manager activation and permission changes."""
    with support_errors():
        return service.update_manager(
            actor.actor(), user_id, data.model_dump(exclude_unset=True)
        )


@router.patch(
    "/users/{user_id}",
    response_model=AdminUserOut,
    dependencies=[Depends(require_csrf)],
)
def update_customer_status(
    user_id: uuid.UUID,
    data: UserStatusUpdate,
    actor: Annotated[Account, Depends(admin_only)],
    service: Annotated[AdminService, Depends(get_admin_service)],
):
    """Apply a customer activation change through the admin service."""
    with support_errors():
        return service.update_customer_status(actor.actor(), user_id, data.is_active)


@router.post(
    "/help-center/import",
    response_model=FAQImportOut,
    dependencies=[Depends(require_csrf)],
)
async def import_help_center_csv(
    request: Request,
    actor: Annotated[Account, Depends(admin_only)],
    service: Annotated[AdminService, Depends(get_admin_service)],
):
    """Parse a bounded CSV upload before invoking the atomic import use case."""
    content_type = (
        request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    )
    if content_type != "text/csv":
        raise HTTPException(status_code=415, detail="Upload a CSV file")
    candidates = parse_faq_csv(await _read_csv_body(request))
    with support_errors():
        return service.import_faqs(actor.actor(), candidates)
