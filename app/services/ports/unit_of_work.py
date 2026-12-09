"""Minimal transaction capability shared by independent application use cases."""

from typing import Protocol


class UnitOfWork(Protocol):
    """Commit staged writes together or roll back the request transaction."""

    def commit(self) -> None: ...
    def rollback(self) -> None: ...
