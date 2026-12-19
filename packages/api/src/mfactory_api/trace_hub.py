"""One database connection that listens for a trace's writes, and wakes the pages that watch the run.

Each write of a trace sends ``NOTIFY mfactory_trace`` with ``<job id>:<run id>:<rev>`` (see ``PostgresTraceStore``).
The hub holds the one connection that listens, for the whole API, and gives each stream that watches a run a queue
to wait on. A stream does not read the notice: it wakes, reads what is new from the database, and waits again. So a
notice that is missed (the connection dropped and came back) costs nothing but a stream's next heartbeat.
"""

import asyncio
import logging
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from types import TracebackType
from typing import Final

import psycopg

from mfactory_core.jobs import CHANNEL

log = logging.getLogger("mfactory.api")

_FIRST_RETRY: Final = 1.0
_LAST_RETRY: Final = 30.0


class TraceHub:
    """Started with the app (``async with hub``). Without a database address it never listens, and is never ready."""

    def __init__(self, url: str | None) -> None:
        self._url: str | None = url
        self._watching: dict[int, set[asyncio.Queue[None]]] = {}
        self._ready: bool = False
        self._task: asyncio.Task[None] | None = None

    @property
    def ready(self) -> bool:
        """Whether the hub is listening now. A stream asks before it starts, and the page polls when it is not."""
        return self._ready

    async def __aenter__(self) -> TraceHub:
        if self._url:
            self._task = asyncio.create_task(self._listen(self._url))
        return self

    async def __aexit__(
        self, kind: type[BaseException] | None, error: BaseException | None, trace: TracebackType | None
    ) -> None:
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
            self._task = None
        self._ready = False

    @contextmanager
    def watch(self, run_id: int) -> Iterator[asyncio.Queue[None]]:
        """A queue that gets an item whenever the run is written. One item stands for any number of writes."""
        queue: asyncio.Queue[None] = asyncio.Queue(maxsize=1)
        self._watching.setdefault(run_id, set()).add(queue)
        try:
            yield queue
        finally:
            watchers = self._watching.get(run_id)
            if watchers is not None:
                watchers.discard(queue)
                if not watchers:
                    del self._watching[run_id]

    def _wake(self, run_id: int | None = None) -> None:
        """Wake the watchers of one run, or of every run."""
        for id_, queues in list(self._watching.items()):
            if run_id is None or id_ == run_id:
                for queue in list(queues):
                    with suppress(asyncio.QueueFull):  # one that is full is awake already
                        queue.put_nowait(None)

    async def _listen(self, url: str) -> None:
        delay: float = _FIRST_RETRY
        while True:
            try:
                async with await psycopg.AsyncConnection.connect(url, autocommit=True, connect_timeout=5) as db:
                    await db.execute(f"LISTEN {CHANNEL}")
                    self._ready = True
                    delay = _FIRST_RETRY
                    self._wake()  # whatever was written while nobody listened
                    async for notice in db.notifies():
                        parts: list[str] = notice.payload.split(":")
                        self._wake(int(parts[1]) if len(parts) == 3 and parts[1].isdigit() else None)
            except (psycopg.Error, OSError) as e:
                reason: str = str(e).strip().splitlines()[0] if str(e).strip() else type(e).__name__
                log.warning("the trace hub cannot listen (%s): trying again in %.0f s", reason, delay)
            self._ready = False
            await asyncio.sleep(delay)
            delay = min(delay * 2, _LAST_RETRY)
