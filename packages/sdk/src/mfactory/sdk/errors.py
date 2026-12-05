"""What the SDK raises when a file declares something the wrong way."""


class DefinitionError(Exception):
    """A pipe or project file builds its declaration the wrong way."""
