"""``python -m mfactory_api`` and the ``mfactory-api`` command."""

import os

import uvicorn

from mfactory_api.container import Container


def main() -> None:
    container = Container(env=os.environ)
    settings = container.settings()
    uvicorn.run(container.app(), host=settings.host, port=settings.port)


if __name__ == "__main__":
    main()
