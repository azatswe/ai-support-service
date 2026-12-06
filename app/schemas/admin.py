"""Admin HTTP request and response contracts."""

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field, model_validator

from app.schemas.auth import UserOut
from app.schemas.base import InputModel


class ManagerCreate(InputModel):
    """Validated administrator request for a new manager account."""

    email: EmailStr
    name: str = Field(min_length=1, max_length=120)
    password: str = Field(min_length=12, max_length=128)
    can_manage_tickets: bool = False
    can_manage_help_center: bool = False


class ManagerUpdate(InputModel):
    """Explicit non-null changes to manager activation and permissions."""

    is_active: bool | None = None
    can_manage_tickets: bool | None = None
    can_manage_help_center: bool | None = None

    @model_validator(mode="after")
    def reject_null_updates(self):
        """Reject explicit nulls while allowing omitted update fields."""
        if any(value is None for value in self.model_dump(exclude_unset=True).values()):
            raise ValueError("Updated fields cannot be null")
        return self


class UserStatusUpdate(InputModel):
    """Customer activation update."""

    is_active: bool


class AdminUserOut(UserOut):
    """Public account projection with creation time for administrators."""

    created_at: datetime


class ManagerTicketStats(BaseModel):
    """Per-manager counts for every ticket lifecycle state."""

    manager_id: uuid.UUID
    manager_name: str
    email: EmailStr
    total: int
    open: int
    in_progress: int
    waiting_customer: int
    resolved: int


class AuditEventOut(BaseModel):
    """Content-minimal audit-history response."""

    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    actor_id: uuid.UUID | None
    actor_name: str
    action: str
    target_type: str
    target_id: str | None
    details: dict[str, object]
    created_at: datetime


class FAQImportOut(BaseModel):
    """Atomic import creation and duplicate-skip counts."""

    created: int
    skipped_duplicates: int
