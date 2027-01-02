---
name: python-best-practices
description: Write clean, professional, fully type-hinted Python using simple OOP and design patterns. Use this skill whenever the user asks to write, add, refactor, review, or design Python code (classes, modules, services, CLIs, APIs, workers, executors, stores, tests), even if they don't mention typing or design patterns. Also use it when choosing between classes and functions, or when a pattern (Strategy, Factory, Repository, Adapter, etc.) might fit, or when deciding how to wire dependencies (dependency injection, composition root, testability). Skip for non-Python languages and for throwaway one-line snippets.
---

# Python best practices

Write Python that a teammate can read in one pass: explicit types, small focused classes, and a design pattern only where it removes real complexity.

## Principles

1. **Simple first.** The simplest code that is correct and clear wins. A plain function beats a class; a class beats a pattern. Add structure only when a concrete need exists today (a second implementation, a seam for testing, shared state), not for hypothetical future needs. Over-engineering is the most common way "OOP" code goes wrong.
2. **Types are documentation the tooling can check.** Annotate every function signature (parameters and return) and every public attribute. This lets a type checker catch bugs (Pyright is configured in `pyproject.toml`) and makes intent obvious without comments.
3. **Depend on behavior, not concrete classes.** Code that accepts a `Protocol` or ABC is easy to test and extend. Constructors receive their collaborators; they don't build them internally. When a request names a behavior that should be configurable or replaceable (backoff, pricing, storage, delivery), make that variation point a `Protocol` with a default implementation. A single concrete class with tuning parameters can't be swapped for a different algorithm without editing it.
4. **One reason to change per class.** If describing a class needs "and", split it.
5. **Make invalid states hard to represent.** Prefer frozen dataclasses, enums, and `Literal` over loose dicts and magic strings.

## Typing rules

- `sdk`, `core`, `agents` and `cli` must run on Python 3.12; the other packages need 3.15. Check `requires-python` in the package's `pyproject.toml` before using newer syntax. Use built-in generics and union syntax: `list[str]`, `dict[str, int]`, `str | None`. In the 3.12 packages, quote a forward reference or add `from __future__ import annotations`.
- Annotate all signatures, including `-> None`. Avoid `Any`; when unavoidable, confine it to a boundary (e.g., parsing JSON) and convert to a typed model immediately.
- Use abstract collection types for inputs (`Sequence`, `Mapping`, `Iterable`) and concrete ones for return values (`list`, `dict`). Callers get flexibility; you give a clear promise.
- Use `Protocol` for structural interfaces, `ABC` when you share implementation or want explicit subclassing, `TypeVar`/PEP 695 generics for containers, `Final` for constants, `Self` for fluent return types, `@override` on overridden methods.
- Use `TypedDict` only for dict-shaped data you don't control (external JSON). Use dataclasses or Pydantic models for your own data.

## Structure and style

- **Data**: `@dataclass(frozen=True, slots=True)` for value objects. Use Pydantic only at trust boundaries that need validation (API input, config files).
- **Behavior**: classes with a small public surface; prefix internals with `_`. Keep `__init__` free of I/O and heavy work.
- **Composition over inheritance.** Inherit only to implement an interface; otherwise hold a collaborator as an attribute.
- **Errors**: define a small domain exception hierarchy (`class FactoryError(Exception)`), raise specific subclasses, never catch bare `Exception` except at a top-level boundary where you log and re-raise or convert. Don't return `None` to signal failure when an exception or `Result`-like type is clearer.
- **Naming**: `snake_case` functions/variables, `PascalCase` classes, `UPPER_SNAKE` constants. Names describe intent (`retry_policy`, not `rp`).
- **Docstrings**: one short summary line for every public class and function; add `Args/Returns/Raises` only when the signature doesn't make it obvious. Comments explain *why*, not *what*.
- **Imports**: standard library, third party, local — separated by blank lines. No wildcard imports. Use `pathlib.Path`, `logging` (not `print`), f-strings, context managers for resources, `enum.Enum` for fixed choices.
- **Formatting and tooling**: `ruff check`, with the rules in the root `pyproject.toml`, and a line length of 120. CI does not check formatting, so do not run `ruff format` on code you are not rewriting.
- **Modules**: small and cohesive. Public API exposed via `__all__` or the package `__init__`. Avoid circular imports by depending on interfaces defined in a lower-level module.

## Dependency injection

Plain constructor injection, with no framework. A class declares what it needs as typed constructor parameters and never creates or looks up its own collaborators. This keeps classes testable (pass a fake) and keeps wiring decisions in one place.

- **Inject through `__init__`.** Parameters are typed against a `Protocol`/ABC, stored as private attributes, and used as-is. Required collaborators have no default; optional ones may default to a sensible implementation (`backoff: BackoffPolicy | None = None`).
- **Inject side-effect sources too.** Clocks (`Callable[[], datetime]`), `sleep`, ID generators, and process runners are collaborators. Injecting them makes time-dependent and I/O code deterministic in tests without monkeypatching.
- **Wire in one composition root.** Build the object graph in a single place near the entry point (`main()`, an app factory, or a `build_*` function), using config to choose implementations. Everything below it only receives dependencies. Keep this function plain and explicit; reading it should show how the app is assembled.
- **Don't hide dependencies.** Avoid module-level singletons that classes import and use directly, service locators (`container.get(...)` inside business code), and `@patch`-based tests that exist only because a class builds its own collaborators. Hidden dependencies are invisible in the signature, so they are the ones that surprise you.
- **Pass what's needed, not the whole container.** Inject the specific collaborator (`JobRepository`), not an `AppContext` bag; narrow parameters keep each class's needs obvious.
- **Reach for a DI library only when the graph is large enough that hand-wiring is genuinely painful.** Until then, a composition root of a few lines is simpler and easier to debug.

See the composition-root template in [references/patterns.md](references/patterns.md).

## Choosing a design pattern

Reach for a pattern when you recognize the problem it solves; do not name-drop patterns for their own sake. If you apply one, a short docstring line naming the role (e.g., "Strategy for retry backoff") helps readers.

| Need | Pattern |
|------|---------|
| Swap an algorithm or behavior at runtime (retry policy, pricing rule) | **Strategy** (a `Protocol` plus implementations) |
| Create objects chosen by a key or config without `if/elif` chains | **Factory** (function or registry dict) |
| Hide persistence or an external store behind a domain interface | **Repository** |
| Wrap a third-party API behind your own interface | **Adapter** |
| Add cross-cutting behavior (logging, caching, retries) without touching the core | **Decorator** (wrapper class or Python decorator) |
| Notify several listeners of an event | **Observer** (callbacks or a small event bus) |
| Define a fixed workflow with customizable steps | **Template Method** (or compose Strategies) |
| Give callers one simple entry point over several subsystems | **Facade** |
| Build a complex object step by step | **Builder** (prefer dataclass defaults/keyword args first) |
| Encapsulate an action as an object (queues, undo, jobs) | **Command** |
| Plugins discovered by name | **Registry** |

Python-specific cautions: a module-level instance usually replaces Singleton; first-class functions often replace Strategy and Command classes; `functools.singledispatch` or a dict of callables often replaces Visitor. Prefer these lighter forms when they read better.

See [references/patterns.md](references/patterns.md) for compact, typed examples of the patterns above. Read it when you are about to implement one and want a template.

## Workflow

1. Look at the repo first: its layout, where tests live (check `tests/README.md` or existing test folders), any `pyproject.toml`, naming, and existing base classes or exceptions. Match what is there, because consistency matters more than your preferred layout.
2. Clarify the responsibility: what goes in, what comes out, what can fail.
3. Define the data types and the interface (`Protocol`/ABC) before the implementation.
4. Implement the smallest solution that satisfies the interface; wire dependencies through constructors.
5. Add few tests (`pytest`): usually one that walks the main path through the real entry point. Use the in-memory fakes in `tests/fakes.py`; tests here use no network and no database.
6. Before finishing, check: every signature typed, no unused abstractions, no class that could be a function, no I/O in constructors. Run `make check` and fix what it reports.

## Example: simple, typed, one pattern where it earns its place

```python
from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


class NotificationError(Exception):
    """Raised when a notification cannot be delivered."""


@dataclass(frozen=True, slots=True)
class Message:
    recipient: str
    body: str


class Notifier(Protocol):
    def send(self, message: Message) -> None: ...


class EmailNotifier:
    def __init__(self, smtp_host: str) -> None:
        self._smtp_host = smtp_host

    def send(self, message: Message) -> None: ...  # deliver via SMTP; raise NotificationError on failure


class OrderService:
    """Depends on the Notifier interface, so tests can pass a fake."""

    def __init__(self, notifier: Notifier) -> None:
        self._notifier = notifier

    def confirm(self, customer: str, order_id: str) -> None:
        self._notifier.send(Message(customer, f"Order {order_id} confirmed"))
```

Notice what is absent: no abstract factory, no base class hierarchy, no getters and setters. The `Protocol` is the only abstraction because there is a real second implementation (a test fake) that needs it.
