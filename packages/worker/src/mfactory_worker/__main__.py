"""``mfactory-worker``: the compose file's worker service. Runs until it is stopped."""

import logging
import os
import signal
import socket
import sys
import tempfile
import threading
from pathlib import Path
from types import FrameType

from mfactory_agents import AgentLoader
from mfactory_agents.langgraph_runner import LangGraphRunner
from mfactory_agents.store import AgentStore, agent_store_state
from mfactory_core.errors import FactoryError
from mfactory_core.jobs import JobStore, job_store_state
from mfactory_worker.worker import Worker


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    jobs, deployments = job_store_state(os.environ), agent_store_state(os.environ)
    if jobs.store is None or deployments.store is None:
        print(f"Error: {jobs.error or deployments.error}", file=sys.stderr)
        return 1
    store: JobStore = jobs.store
    agents: AgentStore = deployments.store
    stop = threading.Event()

    def stop_after_this_job(signum: int, frame: FrameType | None) -> None:
        stop.set()

    signal.signal(signal.SIGTERM, stop_after_this_job)
    signal.signal(signal.SIGINT, stop_after_this_job)
    name: str = f"{socket.gethostname()}:{os.getpid()}"
    try:
        with tempfile.TemporaryDirectory(prefix="mfactory-agents-") as snapshots:
            worker = Worker(name, store, agents, AgentLoader(), LangGraphRunner(), os.environ, Path(snapshots))
            logging.getLogger("mfactory.worker").info("%s is waiting for jobs", name)
            worker.run_forever(stop)
    except FactoryError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
