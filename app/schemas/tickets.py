"""Tickets HTTP request and response contracts."""

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.domain.records import MessageRecord
from app.domain.types import TicketStatus
from app.schemas.base import InputModel


class TicketOut(BaseModel):
    """Support-case response preserving ownership and timestamps."""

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
    """Optional validated case assignment, priority and status changes."""

    status: TicketStatus | None = None
    priority: str | None = Field(default=None, pattern="^(low|normal|high|urgent)$")
    assignee_id: uuid.UUID | None = None


class TicketCreate(InputModel):
    """Initial subject and message for a customer case."""

    subject: str = Field(min_length=4, max_length=240)
    message: str = Field(min_length=1, max_length=4000)


class MessageOut(BaseModel):
    """Public conversation message response."""

    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    role: str
    content: str
    created_at: datetime
    is_mine: bool

    @classmethod
    def for_viewer(cls, message: MessageRecord, viewer_id: uuid.UUID) -> "MessageOut":
        return cls(
            id=message.id,
            role=message.role,
            content=message.content,
            created_at=message.created_at,
            is_mine=message.is_mine(viewer_id),
        )
