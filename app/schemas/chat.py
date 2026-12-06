"""Chat HTTP request and response contracts."""

import uuid

from pydantic import BaseModel, Field

from app.schemas.base import InputModel


class ChatInput(InputModel):
    """Bounded message and optional existing thread identifier."""

    message: str = Field(min_length=1, max_length=4000)
    thread_id: uuid.UUID | None = None


class ChatOut(BaseModel):
    """Chat answer and optional ticket escalation response."""

    thread_id: uuid.UUID
    answer: str
    ticket_id: uuid.UUID | None = None
    escalated: bool = False
