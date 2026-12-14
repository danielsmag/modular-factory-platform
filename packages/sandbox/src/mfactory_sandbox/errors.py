"""What the sandbox refuses, each with the HTTP status the server answers it with."""


class SandboxError(Exception):
    """A request the sandbox cannot do. The message says why."""

    status = 500


class BadRequestError(SandboxError):
    """The request is wrong: a name or a path that is not allowed, a body that is not what it should be."""

    status = 400


class NotFoundError(SandboxError):
    status = 404


class TooLargeError(SandboxError):
    status = 413
