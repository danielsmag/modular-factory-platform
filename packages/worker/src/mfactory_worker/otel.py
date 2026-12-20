"""The optional OTLP export of a run's trace: OpenTelemetry GenAI spans, for any OTLP backend.

PostgreSQL is where a run's trace is kept and read (``trace_writer.py``). This is a second, optional copy for a team's
own tracing backend (Langfuse, Phoenix, Jaeger, Tempo): the same events a ``TraceWriter`` is told, as spans. It has no
vendor SDK. It is off unless ``OTEL_EXPORTER_OTLP_ENDPOINT`` is set, and then the standard variables
(``OTEL_EXPORTER_OTLP_HEADERS``, ``OTEL_SERVICE_NAME``, ``OTEL_EXPORTER_OTLP_TIMEOUT``) apply, as the OpenTelemetry
SDK reads them. It sends OTLP over HTTP (``http/protobuf``).

A run is one ``invoke_agent {agent}`` span, with a child ``execute_tool {tool}`` span for each tool call and an event
for each model turn. They carry names, timings, tokens, the estimated cost and the status, and, only when
``[trace] otlp_content`` is on, the model's text and the tools' arguments and answers, always through the run's
``Redactor``. The names follow OpenTelemetry's GenAI conventions, which are still in development; ``mfactory.*``
attributes are this platform's own.

A broken backend never stops a run: the exporter sends in the background, and an error in building a span is logged
by ``TraceWriter``, which then stops feeding it.
"""

import logging
from collections.abc import Mapping
from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Any, Final

from opentelemetry.trace import Span, SpanKind, Status, StatusCode, Tracer, set_span_in_context

from mfactory_agents import RunEvent, TextDelta, TextDone, TokensUsed, ToolEnded, ToolStarted
from mfactory_core.jobs import MAX_TEXT_CHARS, MAX_TOOL_OUTPUT_CHARS, Run, RunStatus, clip
from mfactory_core.redact import Redactor
from mfactory_core.usage import TokenUsage

if TYPE_CHECKING:  # the SDK is imported only when the export is on
    from opentelemetry.sdk.trace import TracerProvider

log = logging.getLogger("mfactory.worker")

ENDPOINT_ENV: Final = "OTEL_EXPORTER_OTLP_ENDPOINT"
TRACES_ENDPOINT_ENV: Final = "OTEL_EXPORTER_OTLP_TRACES_ENDPOINT"
SERVICE_NAME: Final = "mfactory-worker"


def _nanoseconds(stamp: datetime) -> int:
    return int(stamp.timestamp() * 1_000_000_000)


class OtelListener:
    """One run's spans. Told what the agent does, as ``TraceWriter`` is, and when the run ends."""

    def __init__(self, tracer: Tracer, run: Run, redactor: Redactor, content: bool) -> None:
        self._tracer = tracer
        self._redact = redactor
        self._content = content
        provider, _, model = run.model.rpartition(":")
        attributes: dict[str, Any] = {
            "gen_ai.operation.name": "invoke_agent",
            "gen_ai.agent.name": run.agent,
            "mfactory.job.id": run.job_id,
            "mfactory.job.step": run.step,
            "mfactory.job.visit": run.visit,
            "mfactory.job.attempt": run.attempt,
            "mfactory.run.id": run.id,
            "mfactory.worker": run.worker,
        }
        if model:
            attributes["gen_ai.request.model"] = model
        if provider:
            attributes["gen_ai.provider.name"] = provider
        self._span: Span = tracer.start_span(
            f"invoke_agent {run.agent}",
            kind=SpanKind.INTERNAL,
            attributes=attributes,
            start_time=_nanoseconds(run.started_at),
        )
        self._context = set_span_in_context(self._span)
        self._tools: dict[str, Span] = {}
        self._texts: dict[int, str] = {}
        self._usage = TokenUsage()
        self._ended = False

    def __call__(self, event: RunEvent) -> None:
        if self._ended:
            return
        match event:
            case TextDelta(turn, text):
                if self._content:
                    self._texts[turn] = clip(self._texts.get(turn, "") + text, MAX_TEXT_CHARS)
                else:
                    self._texts[turn] = ""  # a turn is told of, its words are not kept
            case TextDone(turn):
                attributes: dict[str, Any] = {"mfactory.turn": turn}
                if self._content:
                    attributes["gen_ai.output.text"] = self._redact(self._texts.get(turn, ""))
                self._span.add_event("mfactory.turn", attributes)
            case ToolStarted(call_id, name, args):
                attributes = {
                    "gen_ai.operation.name": "execute_tool",
                    "gen_ai.tool.name": name,
                    "gen_ai.tool.call.id": call_id,
                }
                if self._content:
                    attributes["gen_ai.tool.call.arguments"] = self._redact(str(self._redact.data(dict(args))))
                self._tools[call_id] = self._tracer.start_span(
                    f"execute_tool {name}", context=self._context, kind=SpanKind.INTERNAL, attributes=attributes
                )
            case ToolEnded(call_id, output, error):
                span: Span | None = self._tools.pop(call_id, None)
                if span is not None:
                    if self._content:
                        span.set_attribute("gen_ai.tool.call.result", self._redact(clip(output, MAX_TOOL_OUTPUT_CHARS)))
                    if error:
                        span.set_attribute("error.type", "tool_error")
                        span.set_status(Status(StatusCode.ERROR))
                    span.end()
            case TokensUsed(usage):
                self._usage = usage

    def note(self, text: str) -> None:
        """Something the platform did in this run (a commit, a pull request): an event, only when content is on."""
        if self._ended or not self._content:
            return
        self._span.add_event("mfactory.note", {"mfactory.note.text": self._redact(text)})

    def finish(
        self,
        status: RunStatus,
        outcome: str | None,
        error: str,
        usage: TokenUsage | None,
        cost: Decimal | None,
    ) -> None:
        """End the run's span, and any tool call that was still waiting for its answer."""
        if self._ended:
            return
        self._ended = True
        for span in self._tools.values():
            span.set_attribute("error.type", "run_ended")
            span.set_status(Status(StatusCode.ERROR))
            span.end()
        self._tools.clear()
        used: TokenUsage = usage or self._usage
        attributes: dict[str, Any] = {"mfactory.run.status": status}
        if outcome:
            attributes["mfactory.run.outcome"] = outcome
        if used.total:
            attributes |= {
                "gen_ai.usage.input_tokens": used.input_tokens,
                "gen_ai.usage.output_tokens": used.output_tokens,
            }
            if used.cache_read_tokens:
                attributes["gen_ai.usage.cache_read.input_tokens"] = used.cache_read_tokens
            if used.cache_write_tokens:
                attributes["gen_ai.usage.cache_creation.input_tokens"] = used.cache_write_tokens
        if cost is not None:
            attributes["mfactory.run.cost_usd"] = float(cost)
        self._span.set_attributes(attributes)
        if status == "failed":
            self._span.set_attribute("error.type", "run_failed")
            description: str = self._redact(error) if self._content and error else ""
            self._span.set_status(Status(StatusCode.ERROR, description or None))
        elif status == "succeeded":
            self._span.set_status(Status(StatusCode.OK))
        self._span.end()


class OtelExport:
    """The export of one worker: makes each run's listener, and flushes what is waiting when the worker stops."""

    def __init__(self, provider: TracerProvider, content: bool) -> None:
        self._provider = provider
        self._tracer: Tracer = provider.get_tracer("mfactory.worker")
        self._content = content

    def listener(self, run: Run, redactor: Redactor) -> OtelListener:
        return OtelListener(self._tracer, run, redactor, self._content)

    def shutdown(self) -> None:
        self._provider.shutdown()


def otel_export(env: Mapping[str, str], *, content: bool = False) -> OtelExport | None:
    """The export, or None unless ``OTEL_EXPORTER_OTLP_ENDPOINT`` (or its traces form) is set.

    The OpenTelemetry SDK and the OTLP exporter are imported here, so a worker without an endpoint never loads them.
    The exporter reads its own variables (headers, timeout, certificates) from the process environment.
    """
    if not (env.get(ENDPOINT_ENV) or env.get(TRACES_ENDPOINT_ENV)):
        return None
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    provider = TracerProvider(resource=Resource.create({"service.name": env.get("OTEL_SERVICE_NAME") or SERVICE_NAME}))
    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
    log.info("exporting each run's trace over OTLP%s", " with its text and tool calls" if content else "")
    return OtelExport(provider, content)
