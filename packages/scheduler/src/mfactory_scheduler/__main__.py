"""``mfactory-scheduler``: the compose file's scheduler service. Runs until it is stopped."""

import logging
import os
import signal
import sys
import threading
from pathlib import Path
from types import FrameType

from mfactory_connections import GitHubConnectionTokens, connections_state
from mfactory_core.bundles.connections import GITHUB_ROLE, BundleConnections
from mfactory_core.errors import FactoryError
from mfactory_core.github import HttpGitHubClient
from mfactory_core.home import PlatformSettings, find_home, load_platform_settings
from mfactory_core.home_source import build_home_source, github_tokens
from mfactory_core.init import DATABASE_ENV
from mfactory_core.jobs import JobService, job_store_state
from mfactory_core.projects import FOLDER, build_project_loader
from mfactory_scheduler.lock import AdvisoryLock
from mfactory_scheduler.scheduler import Scheduler


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    state = job_store_state(os.environ)
    if state.store is None:
        print(f"Error: {state.error}", file=sys.stderr)
        return 1
    try:
        home: Path = find_home(Path.cwd(), os.environ)
        settings: PlatformSettings = load_platform_settings(home, os.environ)
    except FactoryError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    loader = build_project_loader(home)  # kept, so a Python project file is run again only when it changes
    bundles = BundleConnections(home, loader)
    tokens = GitHubConnectionTokens(
        connections_state(home, os.environ), conn_id_for=lambda repo: bundles.for_repo(repo, GITHUB_ROLE)
    )
    github = HttpGitHubClient(settings.github.api_url, github_tokens(os.environ, settings.github.api_url, tokens))
    scheduler = Scheduler(
        lambda: loader.load(home / FOLDER, home),
        github,
        JobService(build_home_source(home, os.environ, connection=tokens), state),
        settings.issues.label,
        settings.issues.public_url,
        traces=state.traces,
        keep_days=settings.trace.keep_days,
    )
    stop = threading.Event()

    def stop_now(signum: int, frame: FrameType | None) -> None:
        stop.set()

    signal.signal(signal.SIGTERM, stop_now)
    signal.signal(signal.SIGINT, stop_now)
    logging.getLogger("mfactory.scheduler").info(
        "following issues labelled %r every %d s", settings.issues.label, settings.refresh.seconds
    )
    scheduler.run_forever(stop, settings.refresh.seconds, AdvisoryLock(os.environ[DATABASE_ENV]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
