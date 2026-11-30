from uuid import UUID
from datetime import datetime, timedelta, timezone

import jwt
from sqlalchemy.orm import sessionmaker

from app.models import Ticket, TicketStatus, User, UserRole
from app.security import JWT_AUDIENCE, JWT_ISSUER, JWT_PRIVATE_KEY, create_session, hash_password


def csrf(client):
    return client.get("/api/auth/csrf").json()["csrf_token"]


def register(client, email="customer@example.com"):
    token = csrf(client)
    return client.post("/api/auth/register", headers={"X-CSRF-Token": token}, json={"email": email, "name": "Customer", "password": "customer-password-long"})


def test_registration_rejects_submitted_role_and_requires_csrf(client):
    token = csrf(client)
    response = client.post("/api/auth/register", headers={"X-CSRF-Token": token}, json={"email": "customer@example.com", "name": "Customer", "password": "customer-password-long", "role": "manager"})
    assert response.status_code == 422
    response = register(client)
    assert response.status_code == 201
    assert response.json()["role"] == "customer"


def test_manager_endpoints_reject_customer(client):
    assert register(client).status_code == 201
    assert client.get("/api/manager/tickets").status_code == 403


def test_every_manager_route_rejects_customer(client):
    assert register(client).status_code == 201
    token = csrf(client)
    headers = {"X-CSRF-Token": token}
    faq = {"question": "How can I get help?", "answer": "Contact support", "category": "General", "is_published": True}
    responses = [
        client.get("/api/manager/tickets"),
        client.patch("/api/manager/tickets/00000000-0000-0000-0000-000000000001", headers=headers, json={"status": "resolved"}),
        client.get("/api/manager/faqs"),
        client.post("/api/manager/faqs", headers=headers, json=faq),
        client.put("/api/manager/faqs/00000000-0000-0000-0000-000000000001", headers=headers, json=faq),
    ]
    assert [response.status_code for response in responses] == [403] * 5


def test_role_claim_does_not_override_database_role(client):
    assert register(client).status_code == 201
    user_id = client.get("/api/auth/me").json()["id"]
    now = datetime.now(timezone.utc)
    token = jwt.encode({"sub": user_id, "role": "manager", "iat": now, "exp": now + timedelta(hours=1), "iss": JWT_ISSUER, "aud": JWT_AUDIENCE}, JWT_PRIVATE_KEY, algorithm="EdDSA")
    client.cookies.set("support_session", token)
    assert client.get("/api/manager/tickets").status_code == 403


def test_hs256_tokens_are_rejected(client, db_engine):
    manager = User(email="manager@example.com", name="Manager", password_hash=hash_password("manager-password-long"), role=UserRole.manager)
    testing_session = sessionmaker(bind=db_engine, autoflush=False, expire_on_commit=False)
    with testing_session.begin() as session:
        session.add(manager)
        session.flush()
        manager_id = str(manager.id)
    now = datetime.now(timezone.utc)
    forged = jwt.encode({"sub": manager_id, "iat": now, "exp": now + timedelta(hours=1), "iss": JWT_ISSUER, "aud": JWT_AUDIENCE}, "attacker-controlled-key-for-test-not-secret", algorithm="HS256")
    client.cookies.set("support_session", forged)
    assert client.get("/api/manager/tickets").status_code == 401


def test_customer_cannot_read_another_customers_ticket(client):
    assert register(client, "first@example.com").status_code == 201
    token = csrf(client)
    ticket = client.post("/api/tickets", headers={"X-CSRF-Token": token}, json={"subject": "Billing issue", "message": "Please check this invoice"})
    assert ticket.status_code == 201
    ticket_id = ticket.json()["id"]
    client.cookies.clear()
    client.headers.pop("X-CSRF-Token", None)
    assert register(client, "second@example.com").status_code == 201
    response = client.get(f"/api/tickets/{ticket_id}/messages")
    assert response.status_code == 404


def test_unknown_chat_question_creates_ticket(client, db_engine):
    assert register(client).status_code == 201
    token = csrf(client)
    response = client.post("/api/chat/messages", headers={"X-CSRF-Token": token}, json={"message": "Please help me with my custom issue"})
    assert response.status_code == 200
    result = response.json()
    assert result["escalated"] is True
    assert UUID(result["ticket_id"])
    with db_engine.connect() as connection:
        assert connection.execute(Ticket.__table__.select()).fetchone() is not None


def test_customer_thread_cannot_be_reused_by_another_customer(client):
    assert register(client, "first@example.com").status_code == 201
    token = csrf(client)
    first = client.post("/api/chat/messages", headers={"X-CSRF-Token": token}, json={"message": "Please contact a manager"}).json()
    client.cookies.clear()
    client.headers.pop("X-CSRF-Token", None)
    assert register(client, "second@example.com").status_code == 201
    token = csrf(client)
    response = client.post("/api/chat/messages", headers={"X-CSRF-Token": token}, json={"message": "Continue", "thread_id": first["thread_id"]})
    assert response.status_code == 404


def test_manager_can_assign_and_update_a_ticket(client, db_engine):
    token = csrf(client)
    manager = User(email="manager@example.com", name="Manager", password_hash=hash_password("manager-password-long"), role=UserRole.manager)
    customer = User(email="customer@example.com", name="Customer", password_hash=hash_password("customer-password-long"), role=UserRole.customer)
    testing_session = sessionmaker(bind=db_engine, autoflush=False, expire_on_commit=False)
    with testing_session.begin() as session:
        session.add_all([manager, customer])
        session.flush()
        ticket = Ticket(customer_id=customer.id, subject="Account access", status=TicketStatus.open)
        session.add(ticket)
        session.flush()
        ticket_id = ticket.id
    client.cookies.set("support_session", create_session(manager))
    response = client.patch(f"/api/manager/tickets/{ticket_id}", headers={"X-CSRF-Token": token}, json={"status": "in_progress", "assignee_id": str(manager.id)})
    assert response.status_code == 200
    assert response.json()["status"] == "in_progress"
    assert response.json()["assignee_id"] == str(manager.id)
