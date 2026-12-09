"""Translate expected support failures at the HTTP boundary."""

from contextlib import contextmanager

from fastapi import HTTPException

from app.domain import (
    Conflict,
    InvalidOperation,
    NotFound,
    PermissionDenied,
    SupportError,
)
from app.domain.errors import Unauthorized, Unavailable


@contextmanager
def support_errors():
    """Translate expected application failures without exposing persistence exceptions."""
    try:
        yield
    except SupportError as error:
        statuses = {
            NotFound: 404,
            PermissionDenied: 403,
            Conflict: 409,
            InvalidOperation: 422,
            Unauthorized: 401,
            Unavailable: 503,
        }
        raise HTTPException(
            status_code=statuses[type(error)], detail=str(error)
        ) from None
