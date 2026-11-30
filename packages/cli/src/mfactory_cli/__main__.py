"""``python -m mfactory_cli`` and the ``mfactory`` command."""

import argparse
from collections.abc import Sequence
from importlib.metadata import PackageNotFoundError, version

PACKAGE = "mfactory-cli"
UNKNOWN = "0.0.0"


def package_version() -> str:
    try:
        return version(PACKAGE)
    except PackageNotFoundError:
        return UNKNOWN


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="mfactory", description="The modular-factory platform command line.")
    parser.add_argument("--version", action="version", version=f"%(prog)s {package_version()}")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    build_parser().parse_args(argv)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
