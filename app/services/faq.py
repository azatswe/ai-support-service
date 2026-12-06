"""Use cases own the transaction; all messages, state changes and audits commit together."""

from uuid import UUID

from app.domain import Actor, FAQContent, FAQRecord, NotFound, faq_changes
from app.services.ports.support import SupportWork
from app.services.transaction import transaction


class FAQService:
    """Publish FAQ changes with content-free audit details in the same transaction."""

    def __init__(self, work: SupportWork):
        self.work = work

    def published(self) -> list[FAQRecord]:
        """Return the public article listing in repository-defined display order."""
        return self.work.faqs.published()

    def for_manager(self) -> list[FAQRecord]:
        """List articles for an already authorized help-center caller."""
        return self.work.faqs.for_manager()

    def create(self, actor: Actor, content: FAQContent) -> FAQRecord:
        """Create validated article content for an already authorized caller."""
        with transaction(self.work):
            faq = self.work.faqs.create(content)
            self.work.audit(
                actor, "faq.created", "faq", faq.id, {"is_published": faq.is_published}
            )
        return self.work.faqs.refreshed(faq.id)

    def edit(self, actor: Actor, faq_id: UUID, content: FAQContent) -> FAQRecord:
        """Replace validated article content for an already authorized caller."""
        with transaction(self.work):
            faq = self.work.faqs.get(faq_id)
            if faq is None:
                raise NotFound("FAQ not found")
            changes = faq_changes(faq, content)
            self.work.faqs.save(faq_id, content)
            if changes:
                self.work.audit(actor, "faq.updated", "faq", faq.id, changes)
        return self.work.faqs.refreshed(faq_id)
