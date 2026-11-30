import uuid
import re
from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator

from app.models import TicketStatus, UserRole


class InputModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class UserCreate(InputModel):
    email: EmailStr
    name: str = Field(min_length=1, max_length=120)
    password: str = Field(min_length=12, max_length=128)
    telegram_username: str | None = Field(default=None, max_length=33)

    @field_validator("telegram_username")
    @classmethod
    def normalize_telegram_username(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        username = value.strip().removeprefix("@").lower()
        if not re.fullmatch(r"[a-z][a-z0-9_]{4,31}", username):
            raise ValueError("Telegram username must be 5-32 letters, digits, or underscores")
        return f"@{username}"


class LoginInput(InputModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class MfaCodeInput(InputModel):
    code: str = Field(min_length=1, max_length=32)


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    email: EmailStr
    name: str
    role: UserRole
    telegram_username: str | None = None
    is_active: bool = True
    can_manage_tickets: bool = False
    can_manage_help_center: bool = False


class ManagerCreate(InputModel):
    email: EmailStr
    name: str = Field(min_length=1, max_length=120)
    password: str = Field(min_length=12, max_length=128)
    can_manage_tickets: bool = False
    can_manage_help_center: bool = False


class ManagerUpdate(InputModel):
    is_active: bool | None = None
    can_manage_tickets: bool | None = None
    can_manage_help_center: bool | None = None

    @model_validator(mode="after")
    def reject_null_updates(self):
        if any(value is None for value in self.model_dump(exclude_unset=True).values()):
            raise ValueError("Updated fields cannot be null")
        return self


class UserStatusUpdate(InputModel):
    is_active: bool


class AdminUserOut(UserOut):
    created_at: datetime


class ManagerTicketStats(BaseModel):
    manager_id: uuid.UUID
    manager_name: str
    email: EmailStr
    total: int
    open: int
    in_progress: int
    waiting_customer: int
    resolved: int


class AuditEventOut(BaseModel):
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
    created: int
    skipped_duplicates: int


class FAQInput(InputModel):
    question: str = Field(min_length=4, max_length=500)
    answer: str = Field(min_length=2, max_length=10000)
    category: str = Field(default="General", min_length=1, max_length=80)
    is_published: bool = True


class FAQOut(FAQInput):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID


class ChatInput(InputModel):
    message: str = Field(min_length=1, max_length=4000)
    thread_id: uuid.UUID | None = None


class ChatOut(BaseModel):
    thread_id: uuid.UUID
    answer: str
    ticket_id: uuid.UUID | None = None
    escalated: bool = False


class TicketOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    customer_id: uuid.UUID
    assignee_id: uuid.UUID | None
    subject: str
    status: TicketStatus
    priority: str
    created_at: datetime
    updated_at: datetime


class TicketUpdate(InputModel):
    status: TicketStatus | None = None
    priority: str | None = Field(default=None, pattern="^(low|normal|high|urgent)$")
    assignee_id: uuid.UUID | None = None


class TicketCreate(InputModel):
    subject: str = Field(min_length=4, max_length=240)
    message: str = Field(min_length=1, max_length=4000)


class MessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    role: str
    content: str
    created_at: datetime
