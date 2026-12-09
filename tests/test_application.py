"""Use-case tests replace ports, not ORM internals or HTTP handlers."""

from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest

from app.services.chat import ChatService, KnowledgeAnswerer
from app.services.faq import FAQService
from app.services.tickets import TicketService
from app.domain import (
    Actor, EXISTING_TICKET_ANSWER, FAQContent, FAQRecord, NotFound,
    TicketRecord, TicketStatus, UNKNOWN_ANSWER, UserRole,
)


def setup_work():
    work = Mock()
    actor = Actor(uuid4(), "Customer", UserRole.customer)
    now = datetime.now(timezone.utc)
    ticket = TicketRecord(uuid4(), actor.id, None, "Issue", TicketStatus.open, "normal", now, now)
    work.tickets.latest_active.return_value = ticket
    work.tickets.create.return_value = ticket
    work.messages.add.return_value = uuid4()
    return work, actor, ticket


def test_contact_locks_before_message_flush_and_commits_audit_with_reply():
    work, actor, ticket = setup_work()
    answerer = Mock()
    result = ChatService(work, answerer).send(actor, "Связаться с менеджером")
    assert result.ticket_id == ticket.id
    assert result.answer == EXISTING_TICKET_ANSWER
    calls = [call[0] for call in work.mock_calls]
    assert calls == ["lock_customer", "messages.add", "flush", "tickets.latest_active",
                     "tickets.save", "audit", "messages.link_ticket", "messages.add", "commit"]
    work.tickets.save.assert_called_once_with(ticket, {"updated_at"})
    work.audit.assert_called_once_with(actor, "ticket.customer_contacted", "ticket", ticket.id)
    answerer.answer.assert_not_called()


def test_unknown_thread_rolls_back_without_writes():
    work, actor, _ = setup_work()
    work.messages.recent.return_value = []
    with pytest.raises(NotFound, match="Conversation not found"):
        ChatService(work, Mock()).send(actor, "Связаться с менеджером", uuid4())
    assert [call[0] for call in work.mock_calls] == ["lock_customer", "messages.recent", "rollback"]


def test_history_reverses_recent_rows_and_maps_support_to_assistant():
    work, actor, _ = setup_work()
    work.messages.recent.return_value = [
        SimpleNamespace(role="manager", content="Newest"),
        SimpleNamespace(role="user", content="Oldest"),
    ]
    answerer = Mock()
    answerer.answer.return_value = ("FAQ answer", False)
    result = ChatService(work, answerer).send(actor, "billing", uuid4())
    answerer.answer.assert_called_once_with("billing", [
        {"role": "user", "content": "Oldest"}, {"role": "assistant", "content": "Newest"}])
    assert result.escalated is False
    work.lock_customer.assert_not_called()
    work.tickets.create.assert_not_called()
    work.commit.assert_called_once()


def test_ai_failure_rolls_back_staged_user_message():
    work, actor, _ = setup_work()
    answerer = Mock()
    answerer.answer.side_effect = RuntimeError("provider failed")
    with pytest.raises(RuntimeError, match="provider failed"):
        ChatService(work, answerer).send(actor, "billing")
    work.messages.add.assert_called_once()
    work.flush.assert_called_once()
    work.commit.assert_not_called()
    work.rollback.assert_called_once()


def test_commit_failure_rolls_back_whole_use_case():
    work, actor, _ = setup_work()
    work.commit.side_effect = RuntimeError("audit storage failed")
    with pytest.raises(RuntimeError, match="audit storage failed"):
        TicketService(work).create(actor, "  Issue  ", "Question")
    work.tickets.create.assert_called_once_with(actor.id, "Issue")
    assert work.messages.add.call_count == 2
    work.rollback.assert_called_once()
    work.tickets.refreshed.assert_not_called()


def test_no_faq_match_escalates_without_calling_model():
    knowledge, responder = Mock(), Mock()
    knowledge.candidates.return_value = []
    answerer = KnowledgeAnswerer(knowledge, responder)
    assert answerer.answer("billing", []) == (UNKNOWN_ANSWER, True)
    assert answerer.answer("?!", []) == (UNKNOWN_ANSWER, True)
    knowledge.candidates.assert_called_once_with(["billing"])
    responder.respond.assert_not_called()


def test_faq_evidence_ranking_is_passed_to_responder():
    knowledge, responder = Mock(), Mock()
    first = FAQRecord(uuid4(), "billing", "First", "General", True)
    best = FAQRecord(uuid4(), "billing refund", "Best", "General", True)
    knowledge.candidates.return_value = [first, best]
    responder.respond.return_value = "Answer"
    assert KnowledgeAnswerer(knowledge, responder).answer("billing refund", []) == ("Answer", False)
    responder.respond.assert_called_once_with("billing refund", [best, first], [])


def test_faq_noop_commits_without_new_audit():
    work, actor, _ = setup_work()
    faq = FAQRecord(uuid4(), "Question", "Answer", "General", True)
    work.faqs.get.return_value = faq
    content = FAQContent(faq.question, faq.answer, faq.category, faq.is_published)
    FAQService(work).edit(actor, faq.id, content)
    work.faqs.save.assert_called_once_with(faq.id, content)
    work.audit.assert_not_called()
    work.commit.assert_called_once()
    work.faqs.refreshed.assert_called_once_with(faq.id)


@pytest.mark.parametrize("status, expected_fields", [
    (TicketStatus.open, set()),
    (TicketStatus.waiting_customer, {"status"}),
])
def test_customer_reply_only_saves_transitioned_fields(status, expected_fields):
    work, actor, ticket = setup_work()
    ticket.status = status
    work.tickets.get.return_value = ticket
    TicketService(work).reply(actor, ticket.id, "Reply")
    work.tickets.save.assert_called_once_with(ticket, expected_fields)


def test_manager_reply_does_not_save_unrelated_priority_or_subject():
    work, _, ticket = setup_work()
    actor = Actor(uuid4(), "Manager", UserRole.manager, True)
    work.tickets.get.return_value = ticket
    TicketService(work).reply(actor, ticket.id, "Reply")
    work.tickets.save.assert_called_once_with(ticket, {"status", "assignee_id"})


def test_ticket_patch_saves_only_submitted_fields():
    work, actor, ticket = setup_work()
    work.tickets.get.return_value = ticket
    TicketService(work).update(actor, ticket.id, {"priority": "urgent"})
    work.tickets.save.assert_called_once_with(ticket, {"priority"})
