# 0006: A run's trace is kept in PostgreSQL, and may be exported over OTLP

- Status: accepted, 2026-12-20
- Builds on [0001](0001-jobs-engine.md) (the worker and the jobs' database).

## Context

A job's page shows what each agent did in each try of a step: its text as it is written, its tool calls and their
answers, its tokens and its cost. The pages for a run that is still going need the events as they are made, and a person
or an agent reading a failed run later needs them kept. Teams that already run a tracing backend (Langfuse, Phoenix,
Jaeger, Tempo) want the same runs there. Nothing may send a prompt, a file or a key outside the platform by accident:
LangChain, which runs the agents, exports every call to LangSmith's cloud when `LANGSMITH_TRACING=true` is in the
environment.

## Decision

1. **PostgreSQL is the source of truth.** Each try of a step is a row in `mfactory_job_runs`, and what happened in it is
   a row in `mfactory_job_events`, written as it happens by the worker's `TraceWriter` and read by the API (polling, or
   server-sent events from a `LISTEN` on the same database), the page and the MCP tools. No external service is needed
   for any of it to work.
2. **Nothing is stored unmasked.** A `Redactor` replaces the worker's keys and tokens, the model key the run uses, and
   anything shaped like a well-known credential, with `[secret]`, in every text, tool argument and answer, note and
   error, before it is stored or exported.
3. **LangSmith is off.** `LangGraphRunner` sets `LANGSMITH_TRACING` and `LANGCHAIN_TRACING_V2` to `false` and says so
   when either was on.
4. **The export is optional, and has no vendor SDK.** When `OTEL_EXPORTER_OTLP_ENDPOINT` is set, the worker also sends
   each run as OpenTelemetry spans over OTLP/HTTP: an `invoke_agent {agent}` span, an `execute_tool {tool}` child for
   each call, and an event for each model turn, named after OpenTelemetry's GenAI conventions (which are still in
   development) with `mfactory.*` attributes for the job, step, visit, attempt, outcome and cost. Any OTLP backend takes
   them. The standard variables (`OTEL_EXPORTER_OTLP_HEADERS`, `OTEL_SERVICE_NAME`) apply. Without an endpoint the
   OpenTelemetry SDK and exporter are not imported. The PostgreSQL copy is kept either way.
5. **The export carries metadata by default**: names, timings, tokens, cost and status. The text and the tools'
   arguments and answers go only when `[trace] otlp_content = true` in `platform.toml`, and then through the redactor.
6. **A run's events are kept for 30 days** (`[trace] keep_days`, 0 keeps them for good). Then the scheduler, once a day,
   deletes the events and keeps the run's row, with its tokens and cost.
7. **Cost is an estimate, worked out when the tokens arrive** from a built-in table of list prices that `platform.toml`'s
   `[prices."provider:model"]` can add to or replace, and stored with the run, so a later change of price does not
   rewrite what a run was said to cost. A model with no price shows tokens only.

## Consequences

- The worker depends on `opentelemetry-sdk` and `opentelemetry-exporter-otlp-proto-http` (and so on `protobuf`).
- The export is a copy that cannot stop a run: an error building a span is logged and turns the export off for that
  run, and the batch processor sends in the background. Stopping a worker waits for what is queued, a few seconds longer
  when the backend does not answer.
- Spans have no events for what the model said between tools unless content is on, and there is no span for the wait
  between a tool answering and the model's next call.
- A trace in a backend is not read back by the platform: the page and the MCP tools read PostgreSQL.
- The exporter is HTTP only (`http/protobuf`): `OTEL_EXPORTER_OTLP_PROTOCOL=grpc` is not honored.
- Runs of steps the platform runs itself (checks, merge, verify) are not exported yet; they will open a run of their own
  with `agent` set to the step's type and `model` empty.

## Alternatives

- **LangSmith or Langfuse as the store.** A vendor's SDK and a second source of truth, and prompts and code leave the
  platform unless the user hosts it. PostgreSQL is already there, and an OTLP backend can still be added.
- **Export only, no PostgreSQL copy.** Nothing for the page or the MCP tools to read when no backend is set up.
- **Send content by default.** Useful in a backend, and a trace is a copy of a repository's files. Metadata is the safe
  default, and the user opts in.
- **Redact only the export.** The database is read by the page, the API and agents over MCP, so it is the first place a
  secret must not be.
