"""Public FAQ listing endpoint with response-schema projection."""

from typing import Annotated

from fastapi import APIRouter, Depends

from app.dependencies import get_faq_service
from app.schemas.faq import FAQOut
from app.services.faq import FAQService

router = APIRouter(prefix="/api", tags=["faq"])


@router.get("/faq", response_model=list[FAQOut])
def list_faq(service: Annotated[FAQService, Depends(get_faq_service)]):
    """List published FAQ articles in the established display order."""
    return service.published()
