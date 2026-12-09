"""Compatible python -m app.wait_for_database entry point."""

from app.db.readiness import wait_for_database

if __name__ == "__main__":
    wait_for_database()
