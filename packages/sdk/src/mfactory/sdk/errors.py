"""What the SDK raises: a file declares something the wrong way, or code asks for a connection there is not."""


class DefinitionError(Exception):
    """A pipe or project file builds its declaration the wrong way."""


class ConnectionNotFoundError(LookupError):
    """``Connection.get`` found no connection with that id."""
