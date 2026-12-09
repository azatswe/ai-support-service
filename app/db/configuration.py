"""Build driver URLs at the database adapter boundary."""

from sqlalchemy.engine import URL

from app.config import settings


def database_url() -> URL | str:
    """Preserve explicit URLs and safely quote separately configured credentials."""
    if settings.database_url:
        return settings.database_url
    return URL.create(
        "postgresql+psycopg",
        username=settings.database_user,
        password=settings.database_password,
        host=settings.database_host,
        port=settings.database_port,
        database=settings.database_name,
    )
