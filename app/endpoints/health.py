"""Lightweight process-health HTTP endpoint."""

from fastapi import APIRouter

router = APIRouter()


@router.get("/api/health")
def health():
    """Return process liveness without a database operation."""
    return {"status": "ok"}
