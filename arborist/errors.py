"""Exception types for Arborist."""


class ArboristError(Exception):
    """A normal, user-facing error. Exit code 1."""


class RefusedError(ArboristError):
    """An operation was refused because doing it would be unsafe. Exit code 2."""
