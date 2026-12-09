"""SQLAlchemy adapters: query shape and ORM identity stay outside use cases."""

from dataclasses import asdict
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.db.models import FAQ
from app.db.repositories.records import faq_record
from app.domain import FAQContent, FAQRecord


class SqlKnowledgeBase:
    """Map bounded FAQ searches and targeted article writes to SQLAlchemy."""

    def __init__(self, db: Session):
        self.db = db
        self.loaded: dict[UUID, FAQ] = {}

    def _record(self, row: FAQ) -> FAQRecord:
        self.loaded[row.id] = row
        return faq_record(row)

    def published(self) -> list[FAQRecord]:
        """Return up to 200 published articles ordered by category and question."""
        rows = self.db.scalars(
            select(FAQ)
            .where(FAQ.is_published.is_(True))
            .order_by(FAQ.category, FAQ.question)
            .limit(200)
        ).all()
        return [faq_record(row) for row in rows]

    def for_manager(self) -> list[FAQRecord]:
        """Return up to 500 articles in newest-first order."""
        rows = self.db.scalars(
            select(FAQ).order_by(FAQ.created_at.desc()).limit(500)
        ).all()
        return [faq_record(row) for row in rows]

    def candidates(self, tokens: list[str]) -> list[FAQRecord]:
        """Return at most 50 published token matches before domain ranking."""
        if not tokens:
            return []
        conditions = [
            FAQ.question.ilike(f"%{token}%")
            | FAQ.answer.ilike(f"%{token}%")
            | FAQ.category.ilike(f"%{token}%")
            for token in tokens
        ]
        rows = self.db.scalars(
            select(FAQ).where(FAQ.is_published.is_(True), or_(*conditions)).limit(50)
        ).all()
        return [faq_record(row) for row in rows]

    def get(self, faq_id: UUID) -> FAQRecord | None:
        """Load an article snapshot while retaining its original for change tracking."""
        row = self.db.get(FAQ, faq_id)
        return self._record(row) if row is not None else None

    def create(self, content: FAQContent) -> FAQRecord:
        """Stage an article and flush generated fields without committing."""
        row = FAQ(**asdict(content))
        self.db.add(row)
        self.db.flush()
        return self._record(row)

    def save(self, faq_id: UUID, content: FAQContent) -> None:
        """Apply replacement content to the retained article so no-ops stay no-ops."""
        row = self.db.get(FAQ, faq_id)
        for key, value in asdict(content).items():
            setattr(row, key, value)

    def refreshed(self, faq_id: UUID) -> FAQRecord:
        """Reload the article after the application completes its transaction."""
        row = self.db.get(FAQ, faq_id)
        self.db.refresh(row)
        return faq_record(row)
