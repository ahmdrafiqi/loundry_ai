class ResourceConflict(Exception):
    """Raised when an operation conflicts with a database constraint."""


class ResourceNotFound(Exception):
    """Raised when a requested resource does not exist."""


class InvalidResourceData(Exception):
    """Raised when validly shaped input violates a business constraint."""
