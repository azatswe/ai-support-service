from typing import Annotated

from fastapi import APIRouter, Depends

from app.application import FAQService
from app.dependencies import get_faq_service
from app.schemas import FAQOut

router = APIRouter(prefix="/api", tags=["faq"])


@router.get("/faq", response_model=list[FAQOut])
def list_faq(service: Annotated[FAQService, Depends(get_faq_service)]):
    return service.published()
