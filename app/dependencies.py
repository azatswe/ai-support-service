"""Composition root for support use cases; get_db overrides remain authoritative."""

from typing import Annotated

from fastapi import Depends
from sqlalchemy.orm import Session

from app.ai import OpenAIResponder
from app.application import ChatService, FAQService, KnowledgeAnswerer, TicketService
from app.database import get_db
from app.repositories import SqlSupportWork


def get_work(db: Annotated[Session, Depends(get_db)]) -> SqlSupportWork:
    return SqlSupportWork(db)


def get_chat_service(work: Annotated[SqlSupportWork, Depends(get_work)]) -> ChatService:
    return ChatService(work, KnowledgeAnswerer(work.faqs, OpenAIResponder()))


def get_ticket_service(work: Annotated[SqlSupportWork, Depends(get_work)]) -> TicketService:
    return TicketService(work)


def get_faq_service(work: Annotated[SqlSupportWork, Depends(get_work)]) -> FAQService:
    return FAQService(work)
