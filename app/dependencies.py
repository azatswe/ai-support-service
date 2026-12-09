"""Composition root: all request work units share the canonical get_db dependency."""

from typing import Annotated

from fastapi import Depends
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.db.unit_of_work import SqlAccountWork, SqlSupportWork
from app.integrations.ai import OpenAIResponder
from app.security import mfa
from app.security.passwords import PasswordAdapter
from app.services.admin import AdminService
from app.services.auth import AuthService
from app.services.chat import ChatService, KnowledgeAnswerer
from app.services.faq import FAQService
from app.services.tickets import TicketService


def get_work(db: Annotated[Session, Depends(get_db)]) -> SqlSupportWork:
    """Compose support repositories on the authentication session."""
    return SqlSupportWork(db)


def get_account_work(db: Annotated[Session, Depends(get_db)]) -> SqlAccountWork:
    """Compose account repositories without opening a second session."""
    return SqlAccountWork(db)


def get_auth_service(
    work: Annotated[SqlAccountWork, Depends(get_account_work)],
) -> AuthService:
    """Inject cryptography adapters into the framework-independent auth service."""
    return AuthService(work, PasswordAdapter(), mfa)


def get_admin_service(
    work: Annotated[SqlAccountWork, Depends(get_account_work)],
) -> AdminService:
    """Compose administrator use cases on the shared account work unit."""
    return AdminService(work, PasswordAdapter())


def get_chat_service(work: Annotated[SqlSupportWork, Depends(get_work)]) -> ChatService:
    """Compose chat orchestration with FAQ selection and the optional AI adapter."""
    return ChatService(work, KnowledgeAnswerer(work.faqs, OpenAIResponder()))


def get_ticket_service(
    work: Annotated[SqlSupportWork, Depends(get_work)],
) -> TicketService:
    """Compose ticket use cases on the request support work unit."""
    return TicketService(work)


def get_faq_service(work: Annotated[SqlSupportWork, Depends(get_work)]) -> FAQService:
    """Compose knowledge-base use cases on the request support work unit."""
    return FAQService(work)
