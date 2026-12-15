"""Characterization tests shared by the original and refactored HTTP flows."""

from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

import pytest
from sqlalchemy import event, func, select
from sqlalchemy.orm import Session

from app.config import settings
from app.db.models import AuditEvent, ChatMessage, FAQ, Ticket, TicketStatus, User, UserRole
from app.security.tokens import create_session


@pytest.fixture
def actors(db_engine):
    """Create actors without exercising password hashing in each support test."""
    with Session(db_engine, expire_on_commit=False) as db:
        users = {
            "customer": User(email="one@example.com", name="One", role=UserRole.customer),
            "other": User(email="two@example.com", name="Two", role=UserRole.customer),
            "manager": User(email="manager@example.com", name="Manager", role=UserRole.manager,
                            can_manage_tickets=True, can_manage_help_center=True),
            "editor": User(email="editor@example.com", name="Editor", role=UserRole.manager,
                           can_manage_help_center=True),
            "admin": User(email="admin@example.com", name="Admin", role=UserRole.admin),
        }
        for user in users.values():
            user.password_hash = "unused-by-these-tests"
        db.add_all(users.values())
        db.commit()
        return users


def sign_in(client, user):
    client.cookies.clear()
    client.cookies.set("support_session", create_session(user, mfa_verified=user.role == UserRole.admin))
    return {"X-CSRF-Token": client.get("/api/auth/csrf").json()["csrf_token"]}


def seed_ticket(db_engine, user, **kwargs):
    with Session(db_engine, expire_on_commit=False) as db:
        ticket = Ticket(customer_id=user.id, subject="Example issue", **kwargs)
        db.add(ticket)
        db.commit()
        return ticket


def counts(db_engine):
    with Session(db_engine) as db:
        return tuple(db.scalar(select(func.count()).select_from(model))
                     for model in (Ticket, ChatMessage, AuditEvent))


@pytest.mark.parametrize("status", [TicketStatus.open, TicketStatus.in_progress, TicketStatus.waiting_customer])
def test_explicit_contact_reuses_active_ticket(client, db_engine, actors, status):
    ticket = seed_ticket(db_engine, actors["customer"], status=status)
    headers = sign_in(client, actors["customer"])
    for message in ("Хочу связаться с менеджером", "  СВЯЗАТЬСЯ   С МЕНЕДЖЕРОМ!!!  "):
        response = client.post("/api/chat/messages", headers=headers, json={"message": message})
        assert response.status_code == 200
        assert response.json()["ticket_id"] == str(ticket.id)
        assert response.json()["escalated"] is True
        assert response.json()["answer"] == "У вас уже есть открытое обращение. Передал сообщение в него — менеджер ответит там же."
    assert counts(db_engine) == (1, 4, 2)
    with Session(db_engine) as db:
        assert db.get(Ticket, ticket.id).status == status
        assert set(db.scalars(select(ChatMessage.ticket_id))) == {ticket.id}
        assert list(db.scalars(select(AuditEvent.action))) == ["ticket.customer_contacted"] * 2


def test_contact_selects_latest_active_ticket_for_current_customer(client, db_engine, actors):
    now = datetime.now(timezone.utc)
    seed_ticket(db_engine, actors["customer"], updated_at=now - timedelta(days=2))
    newest = seed_ticket(db_engine, actors["customer"], updated_at=now - timedelta(days=1))
    seed_ticket(db_engine, actors["customer"], status=TicketStatus.resolved, updated_at=now)
    seed_ticket(db_engine, actors["other"], updated_at=now)
    response = client.post("/api/chat/messages", headers=sign_in(client, actors["customer"]),
                           json={"message": "Связаться с менеджером"})
    assert response.status_code == 200
    assert response.json()["ticket_id"] == str(newest.id)


@pytest.mark.parametrize("message", ["Связаться с менеджером", "Please find a human"])
def test_escalation_does_not_reuse_resolved_ticket(client, db_engine, actors, message):
    old = seed_ticket(db_engine, actors["customer"], status=TicketStatus.resolved)
    response = client.post("/api/chat/messages", headers=sign_in(client, actors["customer"]),
                           json={"message": message})
    assert response.status_code == 200
    assert response.json()["ticket_id"] != str(old.id)
    assert counts(db_engine) == (2, 2, 1)
    with Session(db_engine) as db:
        audit = db.scalar(select(AuditEvent))
        assert audit.action == "ticket.created"
        assert audit.details == {"source": "chat_escalation"}


def test_generic_manager_request_preserves_new_ticket_behavior(client, db_engine, actors):
    old = seed_ticket(db_engine, actors["customer"])
    response = client.post("/api/chat/messages", headers=sign_in(client, actors["customer"]),
                           json={"message": "I need a manager please"})
    assert response.status_code == 200
    assert response.json()["ticket_id"] != str(old.id)
    assert counts(db_engine) == (2, 2, 1)


def test_faq_answer_and_continued_thread_do_not_create_ticket(client, db_engine, actors, monkeypatch):
    monkeypatch.setattr(settings, "openai_api_key", "")
    with Session(db_engine) as db:
        db.add(FAQ(question="How do invoices work?", answer="Open the billing page.", category="Billing"))
        db.commit()
    headers = sign_in(client, actors["customer"])
    first = client.post("/api/chat/messages", headers=headers, json={"message": "invoices"})
    assert first.status_code == 200
    result = first.json()
    assert result["answer"] == "Open the billing page."
    assert result["ticket_id"] is None
    assert result["escalated"] is False
    second = client.post("/api/chat/messages", headers=headers,
                         json={"message": "invoices", "thread_id": result["thread_id"]})
    assert second.status_code == 200
    assert second.json()["thread_id"] == result["thread_id"]
    assert counts(db_engine) == (0, 4, 0)


def test_unpublished_faq_is_not_an_answer_source(client, db_engine, actors, monkeypatch):
    monkeypatch.setattr(settings, "openai_api_key", "")
    with Session(db_engine) as db:
        db.add(FAQ(question="Unpublished invoices", answer="Internal draft", is_published=False))
        db.commit()
    assert client.get("/api/faq").json() == []
    response = client.post("/api/chat/messages", headers=sign_in(client, actors["customer"]),
                           json={"message": "invoices"})
    assert response.status_code == 200
    assert response.json()["escalated"] is True
    assert response.json()["answer"] == "Не нашёл ответа в базе знаний и создал обращение для команды поддержки."


def test_missing_thread_creates_no_records(client, db_engine, actors):
    response = client.post("/api/chat/messages", headers=sign_in(client, actors["customer"]),
                           json={"message": "Связаться с менеджером", "thread_id": str(uuid4())})
    assert response.status_code == 404
    assert response.json() == {"detail": "Conversation not found"}
    assert counts(db_engine) == (0, 0, 0)


def test_ticket_reply_lifecycle_and_audits(client, db_engine, actors):
    headers = sign_in(client, actors["customer"])
    response = client.post("/api/tickets", headers=headers,
                           json={"subject": "  Example issue  ", "message": "Initial question"})
    assert response.status_code == 201
    ticket_id = response.json()["id"]
    assert response.json()["subject"] == "Example issue"
    manager_headers = sign_in(client, actors["manager"])
    response = client.post(f"/api/tickets/{ticket_id}/messages", headers=manager_headers,
                           json={"message": "Could you clarify?"})
    assert response.status_code == 201
    assert response.json()["role"] == "manager"
    with Session(db_engine) as db:
        ticket = db.get(Ticket, UUID(ticket_id))
        assert ticket.status == TicketStatus.waiting_customer
        assert ticket.assignee_id == actors["manager"].id
    headers = sign_in(client, actors["customer"])
    response = client.post(f"/api/tickets/{ticket_id}/messages", headers=headers,
                           json={"message": "More detail"})
    assert response.status_code == 201
    assert response.json()["role"] == "user"
    with Session(db_engine) as db:
        assert db.get(Ticket, UUID(ticket_id)).status == TicketStatus.in_progress
        assert set(db.scalars(select(AuditEvent.action))) == {
            "ticket.created", "ticket.reply_sent", "ticket.customer_reply_sent"}
    assert counts(db_engine) == (1, 4, 3)


@pytest.mark.parametrize("actor", ["customer", "manager", "admin"])
def test_resolved_ticket_rejects_reply_without_side_effects(client, db_engine, actors, actor):
    ticket = seed_ticket(db_engine, actors["customer"], status=TicketStatus.resolved)
    response = client.post(f"/api/tickets/{ticket.id}/messages", headers=sign_in(client, actors[actor]),
                           json={"message": "Reply"})
    assert response.status_code == 409
    assert response.json() == {"detail": "This ticket is resolved"}
    assert counts(db_engine) == (1, 0, 0)


@pytest.mark.parametrize("actor, expected", [("other", 404), ("editor", 403)])
def test_ticket_reply_denial_has_no_side_effects(client, db_engine, actors, actor, expected):
    ticket = seed_ticket(db_engine, actors["customer"])
    response = client.post(f"/api/tickets/{ticket.id}/messages", headers=sign_in(client, actors[actor]),
                           json={"message": "Reply"})
    assert response.status_code == expected
    assert counts(db_engine) == (1, 0, 0)


def test_ticket_patch_preserves_noop_and_unassignment(client, db_engine, actors):
    ticket = seed_ticket(db_engine, actors["customer"], assignee_id=actors["manager"].id)
    headers = sign_in(client, actors["manager"])
    url = f"/api/manager/tickets/{ticket.id}"
    assert client.patch(url, headers=headers, json={}).json() == {"detail": "At least one field is required"}
    response = client.patch(url, headers=headers, json={"status": "open"})
    assert response.status_code == 200
    assert counts(db_engine) == (1, 0, 0)
    response = client.patch(url, headers=headers, json={"assignee_id": None, "priority": "urgent"})
    assert response.status_code == 200
    assert response.json()["assignee_id"] is None
    with Session(db_engine) as db:
        audit = db.scalar(select(AuditEvent))
        assert audit.action == "ticket.updated"
        assert audit.details == {
            "assignee_id": {"from": str(actors["manager"].id), "to": None},
            "priority": {"from": "normal", "to": "urgent"},
        }


@pytest.mark.parametrize("inactive", [False, True])
def test_invalid_assignee_preserves_ticket(client, db_engine, actors, inactive):
    target = actors["manager"] if inactive else actors["customer"]
    if inactive:
        with Session(db_engine) as db:
            db.get(User, target.id).is_active = False
            db.commit()
    ticket = seed_ticket(db_engine, actors["customer"])
    response = client.patch(f"/api/manager/tickets/{ticket.id}", headers=sign_in(client, actors["admin"]),
                            json={"assignee_id": str(target.id)})
    assert response.status_code == 422
    assert response.json() == {"detail": "Assignee must be an active manager"}
    assert counts(db_engine) == (1, 0, 0)


def test_faq_create_edit_and_noop_audit(client, db_engine, actors):
    headers = sign_in(client, actors["manager"])
    data = {"question": "How to login?", "answer": "Use the login page", "category": "Accounts", "is_published": False}
    created = client.post("/api/manager/faqs", headers=headers, json=data)
    assert created.status_code == 201
    faq_id = created.json()["id"]
    assert client.get("/api/faq").json() == []
    assert client.put(f"/api/manager/faqs/{faq_id}", headers=headers, json=data).status_code == 200
    data.update(answer="Use your account page", is_published=True)
    assert client.put(f"/api/manager/faqs/{faq_id}", headers=headers, json=data).status_code == 200
    assert client.get("/api/faq").json() == [{**data, "id": faq_id}]
    with Session(db_engine) as db:
        audits = db.scalars(select(AuditEvent).order_by(AuditEvent.created_at)).all()
        assert len(audits) == 2
        edited = next(a for a in audits if a.action == "faq.updated")
        assert edited.details == {"changed_fields": ["answer", "is_published"],
                                  "is_published": {"from": False, "to": True}}


@pytest.mark.parametrize("path, payload", [
    ("/api/tickets", {"subject": "Example issue", "message": "Question"}),
    ("/api/chat/messages", {"message": "Связаться с менеджером"}),
])
def test_audit_failure_rolls_back_entire_request(client, db_engine, actors, path, payload):
    headers = sign_in(client, actors["customer"])

    def fail_audit(mapper, connection, target):
        raise RuntimeError("Simulated audit storage failure")

    event.listen(AuditEvent, "before_insert", fail_audit)
    try:
        with pytest.raises(RuntimeError, match="Simulated audit storage failure"):
            client.post(path, headers=headers, json=payload)
    finally:
        event.remove(AuditEvent, "before_insert", fail_audit)
    assert counts(db_engine) == (0, 0, 0)


@pytest.mark.parametrize("path, actor, expected", [
    ("/api/tickets", "customer", 100),
    ("/api/manager/tickets", "manager", 300),
    ("/api/manager/tickets?status_filter=resolved", "manager", 1),
])
def test_ticket_listing_limits_order_and_filter(client, db_engine, actors, path, actor, expected):
    now = datetime.now(timezone.utc)
    with Session(db_engine) as db:
        db.add_all(Ticket(customer_id=actors["customer"].id, subject=f"Issue {i}",
                          updated_at=now + timedelta(seconds=i)) for i in range(305))
        db.add(Ticket(customer_id=actors["other"].id, subject="Other customer", status=TicketStatus.resolved,
                      updated_at=now + timedelta(days=1)))
        db.commit()
    sign_in(client, actors[actor])
    response = client.get(path)
    assert response.status_code == 200
    items = response.json()
    assert len(items) == expected
    assert items == sorted(items, key=lambda row: row["updated_at"], reverse=True)
    if actor == "customer":
        assert {row["customer_id"] for row in items} == {str(actors["customer"].id)}
    if "status_filter" in path:
        assert {row["status"] for row in items} == {"resolved"}


def test_message_listing_limit_and_order(client, db_engine, actors):
    ticket = seed_ticket(db_engine, actors["customer"])
    now = datetime.now(timezone.utc)
    with Session(db_engine) as db:
        db.add_all(ChatMessage(thread_id=ticket.id, ticket_id=ticket.id, customer_id=ticket.customer_id,
                               role="user", content=str(i), created_at=now + timedelta(seconds=i))
                   for i in range(505))
        db.commit()
    sign_in(client, actors["customer"])
    response = client.get(f"/api/tickets/{ticket.id}/messages")
    assert response.status_code == 200
    assert [row["content"] for row in response.json()] == [str(i) for i in range(500)]


@pytest.mark.parametrize("path, expected", [("/api/faq", 200), ("/api/manager/faqs", 500)])
def test_faq_listing_limits_and_order(client, db_engine, actors, path, expected):
    now = datetime.now(timezone.utc)
    with Session(db_engine) as db:
        db.add_all(FAQ(question=f"Question {i:04d}", answer="Answer", category="General",
                       created_at=now + timedelta(seconds=i)) for i in range(505))
        db.commit()
    sign_in(client, actors["manager"])
    response = client.get(path)
    assert response.status_code == 200
    items = response.json()
    assert len(items) == expected
    numbers = [int(row["question"].split()[-1]) for row in items]
    assert numbers == (list(range(200)) if path == "/api/faq" else list(range(504, 4, -1)))


def test_message_authorship_survives_reassignment(client, db_engine, actors):
    ticket = seed_ticket(db_engine, actors["customer"])
    path = f"/api/tickets/{ticket.id}/messages"
    with Session(db_engine) as db:
        db.get(User, actors["editor"].id).can_manage_tickets = True
        for role in ("manager", "assistant", "user"):
            db.add(ChatMessage(thread_id=ticket.id, ticket_id=ticket.id, customer_id=ticket.customer_id,
                               role=role, content=f"legacy-{role}"))
        db.commit()

    for name in ("customer", "manager", "editor"):
        headers = sign_in(client, actors[name])
        response = client.post(path, headers=headers, json={"message": name})
        assert response.status_code == 201
        assert response.json()["is_mine"] is True
        assert "staff_author_id" not in response.json()

    with Session(db_engine) as db:
        assert db.get(Ticket, ticket.id).assignee_id == actors["editor"].id

    for name in ("manager", "editor", "customer"):
        sign_in(client, actors[name])
        rows = client.get(path).json()
        assert len(rows) == 6
        assert all("staff_author_id" not in row for row in rows)
        mine = {row["content"] for row in rows if row["is_mine"]}
        assert mine == ({name, "legacy-user"} if name == "customer" else {name})

    headers = sign_in(client, actors["manager"])
    forged = {"message": "test", "staff_author_id": str(actors["editor"].id)}
    assert client.post(path, headers=headers, json=forged).status_code == 422
