"""Writes what an agent does in one run to the trace, as it does it.

``TraceWriter`` is the ``RunListener`` of a run. A model's text arrives a few characters at a time: it is written when
the turn starts, then at most every ``interval`` seconds, and at the end of the turn, so a turn costs a handful of
writes and not one per token. A tool call is written when the model asks for it and updated when its answer comes.

A page that cannot be told is not worth stopping the agent for: a trace that cannot be written is logged and the run
goes on. A run that is no longer ``running`` (a second worker took the job after this one's claim ran out, and its
new try ended this one) takes no more writes: the writer stops, and the agent goes on until its save is refused.

Nothing is stored before the run's ``Redactor`` has read it: text, tool arguments and output, notes and errors. A text
is masked whole at each write, so a secret that arrived across two flushes is masked in the end.

The tokens a model reports are written to the run as they arrive, once for each model turn, with the cost they come to
at the run's model's price (see ``mfactory_core.pricing``), so a page can show what a run is spending while it goes on.

The writer can also feed an ``export``, the optional OTLP copy of the trace (``otel.py``): the same events, and the
end of the run. The export is not the trace: an error in it is logged and turns it off for that run, and the run goes
on.
"""

import logging
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Final, Protocol

from mfactory_agents import Noted, RunEvent, TextDelta, TextDone, TokensUsed, ToolEnded, ToolStarted
from mfactory_core.jobs import (
    MAX_EVENTS,
    MAX_TEXT_CHARS,
    MAX_TOOL_OUTPUT_CHARS,
    EventKind,
    JobError,
    Run,
    RunClosedError,
    RunStatus,
    TraceStore,
    clip,
)
from mfactory_core.pricing import PriceBook
from mfactory_core.redact import Redactor
from mfactory_core.usage import TokenUsage

log = logging.getLogger("mfactory.worker")

FLUSH_SECONDS: Final = 0.25
"""The most often one stretch of text is written while the model is still writing it."""


@dataclass(slots=True)
class _Text:
    text: str = ""
    seq: int | None = None
    written: str | None = None  # what the stored event holds; None before the first write
    last: float = 0.0
    done: bool = False


@dataclass(slots=True)
class _Tool:
    seq: int
    name: str
    args: Mapping[str, Any]
    started: float


class RunExport(Protocol):
    """A second place a run's trace goes to (see ``otel.py``): told what the agent does, and how the run ended."""

    def __call__(self, event: RunEvent) -> None: ...

    def note(self, text: str) -> None: ...

    def finish(
        self,
        status: RunStatus,
        outcome: str | None,
        error: str,
        usage: TokenUsage | None,
        cost: Decimal | None,
    ) -> None: ...


class TraceWriter:
    """One run's listener. Used from the thread that runs the agent, and finished once."""

    def __init__(
        self,
        store: TraceStore,
        run: Run,
        clock: Callable[[], float] = time.monotonic,
        interval: float = FLUSH_SECONDS,
        prices: PriceBook | None = None,
        redactor: Redactor | None = None,
        export: RunExport | None = None,
    ) -> None:
        self._store = store
        self._export: RunExport | None = export
        self._run = run
        self._prices: PriceBook = prices or PriceBook()
        self._redact: Redactor = redactor or Redactor()
        self._clock = clock
        self._interval = interval
        self._texts: dict[int, _Text] = {}
        self._tools: dict[str, _Tool] = {}
        self._events = 0
        self._cut = False
        self._usage = TokenUsage()
        self._finished = False

    @property
    def run_id(self) -> int:
        return self._run.id

    # ---- what the agent does ----
    def __call__(self, event: RunEvent) -> None:
        if self._finished:
            return
        if isinstance(event, Noted):
            return self.note(event.text)
        self._to_export(lambda export: export(event))
        try:
            self._handle(event)
        except RunClosedError as e:
            self._stop(e)
        except JobError as e:  # the trace is not the job: carry on
            log.warning("run %s: cannot write the trace: %s", self._run.id, e)

    def _handle(self, event: RunEvent) -> None:
        match event:
            case TextDelta(turn, text):
                turn_text = self._texts.setdefault(turn, _Text())
                if len(turn_text.text) < MAX_TEXT_CHARS:
                    turn_text.text = clip(turn_text.text + text, MAX_TEXT_CHARS)
                if turn_text.seq is None or self._clock() - turn_text.last >= self._interval:
                    self._write_text(turn, turn_text)
            case TextDone(turn):
                done = self._texts.setdefault(turn, _Text())
                done.done = True
                if done.text:
                    self._write_text(turn, done)
            case ToolStarted(call_id, name, args):
                self._flush_texts()
                seq = self._append("tool", self._tool_data(call_id, name, args, "running", "", 0.0))
                if seq is not None:
                    self._tools[call_id] = _Tool(seq, name, args, self._clock())
            case ToolEnded(call_id, output, error):
                tool = self._tools.pop(call_id, None)
                if tool is not None:
                    seconds = self._clock() - tool.started
                    status = "error" if error else "ok"
                    data = self._tool_data(call_id, tool.name, tool.args, status, output, seconds)
                    self._store.update(self._run.id, tool.seq, data)
            case TokensUsed(usage):
                self._usage = usage
                self._store.set_usage(self._run.id, usage, self._cost(usage))

    def _cost(self, usage: TokenUsage) -> Decimal | None:
        return self._prices.cost(self._run.model, usage)

    def _stop(self, error: RunClosedError) -> None:
        log.warning("run %s: %s, so its trace is no longer written", self._run.id, error)
        self._finished = True
        self._to_export(lambda export: export.finish("failed", None, "the run was ended by a newer try", None, None))

    def _to_export(self, call: Callable[[RunExport], None]) -> None:
        """Tell the export something. It is a copy of the trace: if it fails, it is dropped and the run goes on."""
        export = self._export
        if export is None:
            return
        try:
            call(export)
        except Exception as e:  # noqa: BLE001 - a tracing backend must never stop the run
            log.warning("run %s: the OTLP export failed, and is turned off for this run: %s", self._run.id, e)
            self._export = None

    def _append(self, kind: EventKind, data: Mapping[str, Any]) -> int | None:
        """Add an event, or None when the run already holds as many as it keeps (it says so, once, in a last note)."""
        if self._events >= MAX_EVENTS:
            if not self._cut:
                self._cut = True
                text = "The trace is cut here: this run has too many events."
                self._store.append(self._run.id, "note", {"text": text})
            return None
        self._events += 1
        return self._store.append(self._run.id, kind, data).seq

    def _write_text(self, turn: int, item: _Text) -> None:
        if item.written == item.text and item.seq is not None and not item.done:
            return
        data = {"turn": turn, "text": self._redact(item.text), "done": item.done}
        if item.seq is None:
            item.seq = self._append("text", data)
        else:
            self._store.update(self._run.id, item.seq, data)
        item.written = item.text
        item.last = self._clock()

    def _flush_texts(self) -> None:
        for turn, item in self._texts.items():
            if item.text and item.written != item.text:
                self._write_text(turn, item)

    def note(self, text: str) -> None:
        """Something the platform did in this run, such as a commit or a pull request."""
        if self._finished:
            return
        self._to_export(lambda export: export.note(text))
        try:
            self._flush_texts()
            self._append("note", {"text": self._redact(text)})
        except RunClosedError as e:
            self._stop(e)
        except JobError as e:
            log.warning("run %s: cannot write the trace: %s", self._run.id, e)

    # ---- the end ----
    def finish(self, status: RunStatus, *, outcome: str | None = None, error: str = "") -> None:
        """End the run. A tool call still waiting for its answer ended with the run, so it is marked as failed."""
        if self._finished:
            return
        error = self._redact(error)
        try:
            self._flush_texts()
            for call_id, tool in list(self._tools.items()):
                answer = "The run ended before this tool answered."
                data = self._tool_data(call_id, tool.name, tool.args, "error", answer, 0.0)
                self._store.update(self._run.id, tool.seq, data)
            if error:
                self._append("error", {"text": error})
        except RunClosedError as e:
            return self._stop(e)
        except JobError as e:
            log.warning("run %s: cannot write the trace: %s", self._run.id, e)
        self._finished = True
        used: TokenUsage | None = self._usage if self._usage.total else None
        cost: Decimal | None = None if used is None else self._cost(used)
        self._to_export(lambda export: export.finish(status, outcome, error, used, cost))
        try:
            self._store.finish_run(self._run.id, status, outcome=outcome, error=error, usage=used, cost=cost)
        except RunClosedError as e:
            log.warning("run %s: %s, so it is not ended again", self._run.id, e)
        except JobError as e:
            log.warning("run %s: cannot end it in the trace: %s", self._run.id, e)

    def _tool_data(
        self, call_id: str, name: str, args: Mapping[str, Any], status: str, output: str, seconds: float
    ) -> dict[str, Any]:
        shown: dict[str, Any] = self._redact.data(args)
        return {
            "call_id": call_id,
            "name": name,
            "args": {k: clip(v, MAX_TOOL_OUTPUT_CHARS) if isinstance(v, str) else v for k, v in shown.items()},
            "status": status,
            "output": clip(self._redact(output), MAX_TOOL_OUTPUT_CHARS),
            "seconds": round(seconds, 2),
        }
