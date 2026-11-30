import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from app.models import TicketStatus, UserRole


class InputModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class UserCreate(InputModel):
    email: EmailStr
    name: str = Field(min_length=1, max_length=120)
    password: str = Field(min_length=12, max_length=128)


class LoginInput(InputModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    email: EmailStr
    name: str
    role: UserRole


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
