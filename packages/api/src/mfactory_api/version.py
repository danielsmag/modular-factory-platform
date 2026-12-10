"""The platform's version: the image's, which the release workflow builds it with."""

import os
from typing import Final

VERSION_ENV: Final = "MFACTORY_VERSION"
UNKNOWN: Final = "0.0.0"


def package_version() -> str:
    """``MFACTORY_VERSION``, which the image sets (``dev`` for a local build); 0.0.0 outside it."""
    return os.environ.get(VERSION_ENV) or UNKNOWN
