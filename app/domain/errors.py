"""Expected application failures, translated only at transport boundaries."""


class SupportError(Exception):
    """An expected business failure; the presentation layer chooses its HTTP status."""


class NotFound(SupportError):
    pass


class PermissionDenied(SupportError):
    pass


class Conflict(SupportError):
    pass


class InvalidOperation(SupportError):
    pass


class Unauthorized(SupportError):
    """Authentication or verification failed."""


class Unavailable(SupportError):
    """A required external capability is unavailable."""


class PersistenceConflict(Exception):
    """Database integrity conflict reported by a work unit."""
