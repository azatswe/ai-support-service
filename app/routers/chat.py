from typing import Annotated

from fastapi import APIRouter, Depends

from app.application import ChatService
from app.dependencies import get_chat_service
from app.models import User
from app.repositories import actor_record
from app.routers.errors import support_errors
from app.schemas import ChatInput, ChatOut
from app.security import current_user, require_csrf

router = APIRouter(prefix="/api/chat", tags=["chat"])


@router.post("/messages", response_model=ChatOut, dependencies=[Depends(require_csrf)])
def chat(data: ChatInput, service: Annotated[ChatService, Depends(get_chat_service)], user: Annotated[User, Depends(current_user)]):
    with support_errors():
        return service.send(actor_record(user), data.message, data.thread_id)
