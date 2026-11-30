import time

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.database import engine


def wait_for_database(max_attempts: int = 30, retry_interval: float = 2) -> None:
    for attempt in range(max_attempts):
        try:
            with engine.connect() as connection:
                connection.execute(text("SELECT 1"))
            return
        except SQLAlchemyError:
            if attempt + 1 == max_attempts:
                raise RuntimeError("Database connection was not established") from None
            time.sleep(retry_interval)


if __name__ == "__main__":
    wait_for_database()
