"""Administrator account, analytics, and FAQ-import use cases."""

from uuid import UUID

from app.domain.errors import Conflict, InvalidOperation, NotFound, PersistenceConflict
from app.domain.records import Account, Actor, AuditRecord, FAQContent
from app.domain.types import TicketStatus, UserRole
from app.services.ports.accounts import AccountWork, Passwords
from app.services.transaction import transaction


class AdminService:
    """Run administrator operations for an already-authorized caller."""

    def __init__(self, work: AccountWork, passwords: Passwords):
        self.work, self.passwords = work, passwords

    def users(self, search: str | None, limit: int) -> list[Account]:
        """Return a bounded account listing for an already authorized administrator."""
        return self.work.administration.users(search, limit)

    def analytics(self) -> list[dict]:
        """Combine manager identities with per-status ticket counts."""
        managers = self.work.administration.managers()
        counts: dict[UUID, dict[str, int]] = {}
        for manager_id, status, count in self.work.administration.ticket_counts():
            counts.setdefault(manager_id, {})[status.value] = count
        result = []
        for manager in managers:
            bucket = counts.get(manager.id, {})
            result.append(
                dict(
                    manager_id=manager.id,
                    manager_name=manager.name,
                    email=manager.email,
                    total=sum(bucket.values()),
                    open=bucket.get(TicketStatus.open.value, 0),
                    in_progress=bucket.get(TicketStatus.in_progress.value, 0),
                    waiting_customer=bucket.get(TicketStatus.waiting_customer.value, 0),
                    resolved=bucket.get(TicketStatus.resolved.value, 0),
                )
            )
        return result

    def audit_history(self, limit: int, before: UUID | None) -> list[AuditRecord]:
        """Read a bounded audit page before an optional stable cursor."""
        return self.work.administration.audit_history(limit, before)

    def create_manager(
        self,
        actor: Actor,
        email: str,
        name: str,
        password: str,
        can_manage_tickets: bool,
        can_manage_help_center: bool,
    ) -> Account:
        """Create a manager and its permission audit in one transaction."""
        name = name.strip()
        if not name:
            raise InvalidOperation("Name cannot be blank")
        try:
            with transaction(self.work):
                user = self.work.accounts.create(
                    email=email.strip().lower(),
                    name=name,
                    password_hash=self.passwords.hash(password),
                    role=UserRole.manager,
                    can_manage_tickets=can_manage_tickets,
                    can_manage_help_center=can_manage_help_center,
                )
                self.work.audit(
                    actor,
                    "manager.created",
                    "user",
                    user.id,
                    {
                        "permissions": {
                            "tickets": user.can_manage_tickets,
                            "help_center": user.can_manage_help_center,
                        }
                    },
                )
        except PersistenceConflict:
            raise Conflict("An account with this email already exists") from None
        return self.work.accounts.refreshed(user.id)

    def update_manager(self, actor: Actor, user_id: UUID, updates: dict) -> Account:
        """Apply explicit manager activation and permission changes."""
        manager = self.work.accounts.get(user_id)
        if not manager or manager.role != UserRole.manager:
            raise NotFound("Manager not found")
        if not updates:
            raise InvalidOperation("At least one field is required")
        changes = {
            field: {"from": getattr(manager, field), "to": value}
            for field, value in updates.items()
            if getattr(manager, field) != value
        }
        with transaction(self.work):
            self.work.accounts.save(user_id, updates)
            if changes:
                self.work.audit(actor, "manager.updated", "user", user_id, changes)
        return self.work.accounts.refreshed(user_id)

    def update_customer_status(
        self, actor: Actor, user_id: UUID, is_active: bool
    ) -> Account:
        """Apply a customer activation change through the admin service."""
        user = self.work.accounts.get(user_id)
        if not user or user.role != UserRole.customer:
            raise NotFound("Customer not found")
        with transaction(self.work):
            self.work.accounts.save(user_id, {"is_active": is_active})
            if user.is_active != is_active:
                self.work.audit(
                    actor,
                    "customer.status_changed",
                    "user",
                    user_id,
                    {"is_active": {"from": user.is_active, "to": is_active}},
                )
        return self.work.accounts.refreshed(user_id)

    def import_faqs(self, actor: Actor, items: list[FAQContent]) -> dict[str, int]:
        """Deduplicate validated CSV rows, then write all articles and one audit atomically."""
        candidates: list[FAQContent] = []
        seen: set[tuple[str, str]] = set()
        skipped_duplicates = 0
        with transaction(self.work):
            for item in items:
                key = (item.question.casefold(), item.category.casefold())
                exists = self.work.administration.faq_exists(
                    item.question, item.category
                )
                if key in seen or exists:
                    skipped_duplicates += 1
                    continue
                seen.add(key)
                candidates.append(item)
            self.work.administration.add_faqs(candidates)
            self.work.audit(
                actor,
                "help_center.imported",
                "faq",
                details={
                    "created": len(candidates),
                    "skipped_duplicates": skipped_duplicates,
                },
            )
        return {"created": len(candidates), "skipped_duplicates": skipped_duplicates}
