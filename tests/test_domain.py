"""Domain rules run without a database, HTTP request, or AI provider."""

from datetime import datetime, timezone
from uuid import uuid4

import pytest

from app.domain import (
    Actor, ChatIntent, Conflict, FAQContent, FAQRecord, NotFound, PermissionDenied,
    TicketRecord, TicketStatus, UserRole, apply_reply, faq_changes, faq_tokens,
    rank_faqs, require_ticket_access, ticket_changes,
)


def ticket(customer_id, status=TicketStatus.open):
    now = datetime.now(timezone.utc)
    return TicketRecord(uuid4(), customer_id, None, "Question", status, "normal", now, now)


@pytest.mark.parametrize("message, contact, manager", [
    ("  ХОЧУ   связаться с менеджером!!! ", True, True),
    ("Связаться с менеджером", True, True),
    ("I'd like an agent", False, True),
    ("Связаться с менеджером, пожалуйста", False, True),
    ("Invoice question", False, False),
])
def test_contact_intent_is_distinct_from_generic_escalation(message, contact, manager):
    assert ChatIntent.from_message(message) == ChatIntent(contact, manager)


def test_access_denial_precedence_and_ownership():
    customer = Actor(uuid4(), "Customer", UserRole.customer)
    editor = Actor(uuid4(), "Editor", UserRole.manager)
    item = ticket(customer.id)
    assert require_ticket_access(customer, item) is item
    with pytest.raises(NotFound, match="Ticket not found"):
        require_ticket_access(Actor(uuid4(), "Other", UserRole.customer), item)
    with pytest.raises(PermissionDenied, match="Ticket management permission is required"):
        require_ticket_access(editor, None)
    assert require_ticket_access(Actor(uuid4(), "Admin", UserRole.admin), item) is item


def test_reply_transitions_and_resolved_invariant():
    customer = Actor(uuid4(), "Customer", UserRole.customer)
    manager = Actor(uuid4(), "Manager", UserRole.manager, True)
    item = ticket(customer.id)
    assert apply_reply(item, manager) == ("manager", "ticket.reply_sent")
    assert (item.status, item.assignee_id) == (TicketStatus.waiting_customer, manager.id)
    assert apply_reply(item, customer) == ("user", "ticket.customer_reply_sent")
    assert (item.status, item.assignee_id) == (TicketStatus.in_progress, manager.id)
    item.status = TicketStatus.resolved
    with pytest.raises(Conflict, match="This ticket is resolved"):
        apply_reply(item, manager)
    assert item.status == TicketStatus.resolved


def test_faq_tokens_and_stable_top_six_ranking():
    assert faq_tokens("Hi THE the pay-day один 123 aa aaa bbb ccc ddd eee fff") == [
        "the", "pay-day", "один", "123", "aaa", "bbb", "ccc", "ddd"]
    rows = [FAQRecord(uuid4(), "billing", str(i), "General", True) for i in range(8)]
    best = FAQRecord(uuid4(), "billing refund", "Best", "General", True)
    assert rank_faqs(rows + [best], ["billing", "refund"]) == [best, *rows[:5]]


def test_audit_policies_preserve_noop_and_redact_article_contents():
    faq = FAQRecord(uuid4(), "Question?", "Old answer", "General", False)
    assert faq_changes(faq, FAQContent("Question?", "Old answer", "General", False)) == {}
    assert faq_changes(faq, FAQContent("Question?", "New answer", "General", True)) == {
        "changed_fields": ["answer", "is_published"], "is_published": {"from": False, "to": True}}
    item = ticket(uuid4())
    assert ticket_changes(item, {"status": TicketStatus.open}) == {}
    assert ticket_changes(item, {"status": TicketStatus.resolved, "assignee_id": None}) == {
        "status": {"from": "open", "to": "resolved"}}
