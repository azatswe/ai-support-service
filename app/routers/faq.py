from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import FAQ
from app.schemas import FAQOut

router = APIRouter(prefix="/api", tags=["faq"])


@router.get("/faq", response_model=list[FAQOut])
def list_faq(db: Annotated[Session, Depends(get_db)]):
    return db.scalars(select(FAQ).where(FAQ.is_published.is_(True)).order_by(FAQ.category, FAQ.question).limit(200)).all()
