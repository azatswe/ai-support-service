"""Database engine, metadata, and request-scoped session lifecycle."""

from collections.abc import Generator

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.db.configuration import database_url as configured_database_url

database_url = configured_database_url()
engine_options = {"pool_pre_ping": True}
if not str(database_url).startswith("sqlite"):
    engine_options.update(pool_size=10, max_overflow=20)
engine = create_engine(database_url, **engine_options)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


class Base(DeclarativeBase):
    """Shared declarative metadata used by all mappings and migrations."""

    pass


def get_db() -> Generator[Session, None, None]:
    """Yield one request session and close it without implicit commit."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
