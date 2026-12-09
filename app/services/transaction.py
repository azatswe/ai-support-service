"""Use cases own the transaction; all messages, state changes and audits commit together."""

from collections.abc import Iterator
from contextlib import contextmanager

from app.services.ports.unit_of_work import UnitOfWork


@contextmanager
def transaction(work: UnitOfWork) -> Iterator[None]:
    """Join the request's existing transaction; never begin a nested SQL transaction."""
    try:
        yield
        work.commit()
    except Exception:
        work.rollback()
        raise
