"""The installed package's version."""

from importlib.metadata import PackageNotFoundError, version

PACKAGE = "mfactory"
UNKNOWN = "0.0.0"


def package_version() -> str:
    try:
        return version(PACKAGE)
    except PackageNotFoundError:
        return UNKNOWN
