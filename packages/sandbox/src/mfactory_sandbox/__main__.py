"""``mfactory-sandbox``: the compose file's sandbox service. Runs until it is stopped."""

import argparse
import logging
import os
import signal
import sys
import threading
from pathlib import Path
from types import FrameType

from mfactory_sandbox.errors import SandboxError
from mfactory_sandbox.server import make_server
from mfactory_sandbox.workspaces import Workspaces

log = logging.getLogger("mfactory.sandbox")
TOKEN_ENV = "MFACTORY_SANDBOX_TOKEN"
PROXY_ENV = "MFACTORY_SANDBOX_PROXY"
"""The egress proxy's URL, which commands get as their proxy. Empty: they use the network as it is."""
SWEEP_SECONDS = 600


def main() -> int:
    parser = argparse.ArgumentParser(prog="mfactory-sandbox", description=__doc__)
    parser.add_argument("--host", default="0.0.0.0")  # noqa: S104 - inside its own container network
    parser.add_argument("--port", type=int, default=8790)
    parser.add_argument("--root", type=Path, default=Path("/workspaces"))
    options = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    token: str = os.environ.pop(TOKEN_ENV, "")
    if len(token) < 16:
        print(f"Error: {TOKEN_ENV} is not set, or is shorter than 16 characters", file=sys.stderr)
        return 1
    isolate: bool = os.geteuid() == 0
    if not isolate:
        log.warning("not running as root: every workspace belongs to this user, and commands run without limits")
    try:
        workspaces = Workspaces(options.root, isolate=isolate, proxy=os.environ.get(PROXY_ENV) or None)
    except SandboxError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    server = make_server(workspaces, token, options.host, options.port)
    stop = threading.Event()

    def stop_serving(signum: int, frame: FrameType | None) -> None:
        stop.set()

    def sweep_forever() -> None:
        while not stop.wait(SWEEP_SECONDS):
            for name in workspaces.sweep():
                log.info("removed %s: not used for as long as it was made to last", name)

    signal.signal(signal.SIGTERM, stop_serving)
    signal.signal(signal.SIGINT, stop_serving)
    threading.Thread(target=sweep_forever, daemon=True).start()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    log.info("the sandbox is serving workspaces from %s on port %s", options.root, options.port)
    stop.wait()
    server.shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main())
