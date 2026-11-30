# core

The domain library: pipes, the engine, contracts and rules, python steps, job state and claims.
Every other package calls core; none holds rules of its own.

Plan items: A1 contracts and rules, A2 python steps, A3 shared state and handoff.

Status: started. It holds `Settings` and what the dashboard reads (`Projects`, `Queue`, `Planner`,
the `DashboardSource` protocol and `EmptyDashboardSource`). The pipes, engine and state are not here yet.

Core uses the standard library only (no dependencies), so any package can import it. Its types are
plain frozen dataclasses; FastAPI serializes them as they are.

A member of the uv workspace: `uv sync --all-packages` at the repository root installs it.
