"""Faq HTTP request and response contracts."""

import uuid

from pydantic import ConfigDict, Field

from app.schemas.base import InputModel


class FAQInput(InputModel):
    """Bounded knowledge-base article input."""

    question: str = Field(min_length=4, max_length=500)
    answer: str = Field(min_length=2, max_length=10000)
    category: str = Field(default="General", min_length=1, max_length=80)
    is_published: bool = True


class FAQOut(FAQInput):
    """Knowledge-base article response with its stable identifier."""

    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
