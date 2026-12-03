"""Translate expected support failures at the HTTP boundary."""

from contextlib import contextmanager

from fastapi import HTTPException

from app.domain import Conflict, InvalidOperation, NotFound, PermissionDenied, SupportError


@contextmanager
def support_errors():
    try:
        yield
    except SupportError as error:
        statuses = {NotFound: 404, PermissionDenied: 403, Conflict: 409, InvalidOperation: 422}
        raise HTTPException(status_code=statuses[type(error)], detail=str(error)) from None
