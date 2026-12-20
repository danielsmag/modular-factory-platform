"""The optional OTLP export of a run: spans for the run and its tool calls, and no words unless they are asked for."""

from datetime import UTC, datetime
from decimal import Decimal

from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import StatusCode

from mfactory_agents import TextDelta, TextDone, TokensUsed, ToolEnded, ToolStarted
from mfactory_core.jobs import Run
from mfactory_core.redact import Redactor
from mfactory_core.usage import TokenUsage
from mfactory_worker.otel import OtelExport, otel_export

SECRET = "known-model-key-1234"


def spans_of(content: bool) -> list[ReadableSpan]:
    memory = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(memory))
    run = Run(7, 3, "spec", 2, 1, "spec", "anthropic:claude-sonnet-5-5", "w1", "running", datetime.now(UTC))
    listener = OtelExport(provider, content).listener(run, Redactor([SECRET]))

    listener(TextDelta(0, f"Reading with {SECRET}."))
    listener(TextDone(0))
    listener(ToolStarted("c1", "read_file", {"path": "a.py"}))
    listener(ToolEnded("c1", f"print({SECRET!r})"))
    listener(TokensUsed(TokenUsage(1000, 200, cache_read_tokens=400)))
    listener.finish("succeeded", "DONE", "", TokenUsage(1000, 200, cache_read_tokens=400), Decimal("0.00324"))
    return list(memory.get_finished_spans())


def test_a_run_is_exported_as_an_agent_span_with_a_span_for_each_tool_call() -> None:
    tool, agent = spans_of(content=False)  # a child ends before its parent
    assert (agent.name, tool.name) == ("invoke_agent spec", "execute_tool read_file")
    assert tool.parent is not None and tool.parent.span_id == agent.context.span_id
    assert agent.attributes == {
        "gen_ai.operation.name": "invoke_agent",
        "gen_ai.agent.name": "spec",
        "gen_ai.request.model": "claude-sonnet-5-5",
        "gen_ai.provider.name": "anthropic",
        "mfactory.job.id": 3,
        "mfactory.job.step": "spec",
        "mfactory.job.visit": 2,
        "mfactory.job.attempt": 1,
        "mfactory.run.id": 7,
        "mfactory.worker": "w1",
        "mfactory.run.status": "succeeded",
        "mfactory.run.outcome": "DONE",
        "mfactory.run.cost_usd": 0.00324,
        "gen_ai.usage.input_tokens": 1000,
        "gen_ai.usage.output_tokens": 200,
        "gen_ai.usage.cache_read.input_tokens": 400,
    }
    assert agent.status.status_code == StatusCode.OK
    assert [(e.name, dict(e.attributes or {})) for e in agent.events] == [("mfactory.turn", {"mfactory.turn": 0})]
    assert tool.attributes == {
        "gen_ai.operation.name": "execute_tool",
        "gen_ai.tool.name": "read_file",
        "gen_ai.tool.call.id": "c1",
    }
    assert "a.py" not in str(tool.attributes) and SECRET not in str([s.attributes for s in (tool, agent)])

    # With content on, the words come, through the redactor.
    tool, agent = spans_of(content=True)
    assert tool.attributes and agent.events[0].attributes
    assert "a.py" in str(tool.attributes["gen_ai.tool.call.arguments"])
    assert tool.attributes["gen_ai.tool.call.result"] == "print('[secret]')"
    assert agent.events[0].attributes["gen_ai.output.text"] == "Reading with [secret]."

    # Without an endpoint the export is off, and nothing is built.
    assert otel_export({}) is None
