class CommerceError(ValueError):
    """A rejected commerce operation with a client-safe message."""


class Unavailable(CommerceError):
    """A resource is missing or outside the caller's scope."""
