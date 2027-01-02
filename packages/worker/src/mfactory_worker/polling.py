"""The loop of a thread that takes rows from the database, beside the worker's own."""

import logging
import threading
from collections.abc import Callable

from mfactory_core.errors import FactoryError

log = logging.getLogger("mfactory.worker")


def poll(work: Callable[[], bool], stop: threading.Event, seconds: float, what: str) -> None:
    """Call ``work`` until ``stop`` is set, and wait ``seconds`` whenever it says there was nothing to do."""
    while not stop.is_set():
        try:
            worked: bool = work()
        except FactoryError as e:  # the database is down or not ready: wait, and ask again
            log.error("cannot reach the %ss: %s", what, e)
            worked = False
        except Exception:  # nothing restarts this thread, so it must outlive what nobody foresaw
            log.exception("a %s could not be answered", what)
            worked = False
        if not worked:
            stop.wait(seconds)
