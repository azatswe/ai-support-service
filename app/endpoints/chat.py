"""HTTP chat endpoint delegating conversation work to the chat service."""

from typing import Annotated

from fastapi import APIRouter, Depends

from app.dependencies import get_chat_service
from app.domain.records import Account
from app.endpoints.errors import support_errors
from app.schemas.chat import ChatInput, ChatOut
from app.security.csrf import require_csrf
from app.security.permissions import current_user
from app.services.chat import ChatService

router = APIRouter(prefix="/api/chat", tags=["chat"])


@router.post("/messages", response_model=ChatOut, dependencies=[Depends(require_csrf)])
def chat(
    data: ChatInput,
    service: Annotated[ChatService, Depends(get_chat_service)],
    user: Annotated[Account, Depends(current_user)],
):
    """Submit an authenticated message to the chat use case."""
    with support_errors():
        return service.send(user.actor(), data.message, data.thread_id)
