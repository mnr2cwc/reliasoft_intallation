"""Connector errors retain the original built-in exception categories."""


class XfmeaError(Exception):
    """Base for connector-specific errors."""


class ValidationError(XfmeaError, ValueError):
    """Invalid input or unsupported project structure."""


class DependencyError(ValidationError):
    """A link or dependent record prevents a structural edit."""


class ConflictError(ValidationError):
    """A field differs from its expected value."""


class RecordNotFoundError(XfmeaError, KeyError):
    """No record matches this identity or scope."""


class AmbiguousMatchError(XfmeaError, LookupError):
    """A key or search does not uniquely identify a record."""


class SessionError(XfmeaError, RuntimeError):
    """Session unavailable or operation invalid for the current state."""


class CommitUnknownError(SessionError):
    """The database did not confirm commit. Inspect the file before retrying."""


class CommitVerificationError(SessionError):
    """Commit succeeded but independent verification failed."""
