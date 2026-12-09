"""Regression checks for snapshot mapping and SQLAlchemy change tracking."""

from sqlalchemy import event, update
from sqlalchemy.orm import Session

from app.domain import TicketStatus
from app.db.models import Ticket, User
from app.db.repositories.tickets import SqlTickets


def make_ticket(engine):
    with Session(engine, expire_on_commit=False) as db:
        user = User(email="repository@example.com", name="Customer", password_hash="unused")
        db.add(user)
        db.flush()
        ticket = Ticket(customer_id=user.id, subject="Issue")
        db.add(ticket)
        db.commit()
        return ticket.id


def test_partial_save_preserves_unrelated_change_after_snapshot(db_engine):
    """Verify selected columns, not concurrency: SQLite shares one connection."""
    ticket_id = make_ticket(db_engine)
    with Session(db_engine, autoflush=False) as db:
        repository = SqlTickets(db)
        snapshot = repository.get(ticket_id)
        with db_engine.begin() as connection:
            connection.execute(update(Ticket).where(Ticket.id == ticket_id).values(status=TicketStatus.in_progress))
        snapshot.priority = "urgent"
        repository.save(snapshot, {"priority"})
        db.commit()
    with Session(db_engine) as db:
        row = db.get(Ticket, ticket_id)
        assert row.priority == "urgent"
        assert row.status == TicketStatus.in_progress


def test_noop_save_keeps_timestamp_and_emits_no_update(db_engine):
    ticket_id = make_ticket(db_engine)
    updates = []

    def capture(connection, cursor, statement, parameters, context, executemany):
        if statement.lstrip().upper().startswith("UPDATE"):
            updates.append(statement)

    event.listen(db_engine, "before_cursor_execute", capture)
    try:
        with Session(db_engine, autoflush=False) as db:
            repository = SqlTickets(db)
            snapshot = repository.get(ticket_id)
            original_time = snapshot.updated_at
            repository.save(snapshot, {"status"})
            db.commit()
            assert repository.refreshed(ticket_id).updated_at == original_time
    finally:
        event.remove(db_engine, "before_cursor_execute", capture)
    assert updates == []
