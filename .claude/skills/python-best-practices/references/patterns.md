# Typed design pattern templates

Compact templates for Python 3.12 and newer. Copy the shape, rename to the domain, and delete anything you don't need.

## Contents

- Strategy
- Factory / Registry
- Repository
- Adapter
- Decorator
- Observer
- Template Method
- Facade
- Command
- Dependency injection (composition root)

## Strategy

Swap behavior behind a `Protocol`. Often a plain callable is enough; use a class when the strategy has state or configuration.

```python
from typing import Protocol


class BackoffPolicy(Protocol):
    def delay(self, attempt: int) -> float: ...


class FixedBackoff:
    def __init__(self, seconds: float) -> None:
        self._seconds = seconds

    def delay(self, attempt: int) -> float:
        return self._seconds


class ExponentialBackoff:
    def __init__(self, base: float = 0.5, cap: float = 30.0) -> None:
        self._base, self._cap = base, cap

    def delay(self, attempt: int) -> float:
        return min(self._cap, self._base * 2**attempt)
```

## Factory / Registry

Replace `if/elif` on a key with a mapping. Registering new implementations then needs no edits to the factory.

```python
from collections.abc import Callable

ExecutorFactory = Callable[[], "Executor"]

_REGISTRY: dict[str, ExecutorFactory] = {}


def register(name: str) -> Callable[[ExecutorFactory], ExecutorFactory]:
    def decorator(factory: ExecutorFactory) -> ExecutorFactory:
        _REGISTRY[name] = factory
        return factory

    return decorator


def create_executor(name: str) -> "Executor":
    try:
        return _REGISTRY[name]()
    except KeyError:
        raise ValueError(f"Unknown executor: {name!r}") from None
```

## Repository

Domain code talks to an interface; the storage technology stays behind it. An in-memory implementation doubles as a test fake.

```python
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True, slots=True)
class Job:
    id: str
    status: str


class JobRepository(Protocol):
    def get(self, job_id: str) -> Job | None: ...
    def save(self, job: Job) -> None: ...


class InMemoryJobRepository:
    def __init__(self) -> None:
        self._jobs: dict[str, Job] = {}

    def get(self, job_id: str) -> Job | None:
        return self._jobs.get(job_id)

    def save(self, job: Job) -> None:
        self._jobs[job.id] = job
```

## Adapter

Translate a third-party API into the interface your code expects, so vendor details never leak.

```python
class PaymentGateway(Protocol):
    def charge(self, amount_cents: int, token: str) -> str: ...


class StripeGateway:
    def __init__(self, client: "StripeClient") -> None:
        self._client = client

    def charge(self, amount_cents: int, token: str) -> str:
        result = self._client.create_charge(amount=amount_cents, source=token)
        return result.id
```

## Decorator (wrapper)

Add behavior around an object that implements the same interface.

```python
import logging

logger = logging.getLogger(__name__)


class LoggingRepository:
    def __init__(self, inner: JobRepository) -> None:
        self._inner = inner

    def get(self, job_id: str) -> Job | None:
        logger.info("get job %s", job_id)
        return self._inner.get(job_id)

    def save(self, job: Job) -> None:
        logger.info("save job %s", job.id)
        self._inner.save(job)
```

For functions, use a typed decorator:

```python
import functools
from collections.abc import Callable
from typing import ParamSpec, TypeVar

P = ParamSpec("P")
R = TypeVar("R")


def timed(func: Callable[P, R]) -> Callable[P, R]:
    @functools.wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        ...  # measure and log
        return func(*args, **kwargs)

    return wrapper
```

## Observer

A small typed event hub; avoid it if a single direct call suffices.

```python
from collections import defaultdict
from collections.abc import Callable
from typing import Generic, TypeVar

E = TypeVar("E")


class EventBus(Generic[E]):
    def __init__(self) -> None:
        self._handlers: defaultdict[type, list[Callable[[E], None]]] = defaultdict(list)

    def subscribe(self, event_type: type[E], handler: Callable[[E], None]) -> None:
        self._handlers[event_type].append(handler)

    def publish(self, event: E) -> None:
        for handler in self._handlers[type(event)]:
            handler(event)
```

## Template Method

Fix the workflow in a base class; subclasses fill in steps. Prefer composing Strategies if there are more than two or three varying steps.

```python
from abc import ABC, abstractmethod


class Pipeline(ABC):
    def run(self) -> None:
        data = self.extract()
        self.load(self.transform(data))

    @abstractmethod
    def extract(self) -> list[dict[str, str]]: ...

    @abstractmethod
    def transform(self, rows: list[dict[str, str]]) -> list[dict[str, str]]: ...

    @abstractmethod
    def load(self, rows: list[dict[str, str]]) -> None: ...
```

## Facade

One narrow entry point over several collaborators.

```python
class OrderFacade:
    def __init__(
        self,
        inventory: "Inventory",
        payments: PaymentGateway,
        notifier: "Notifier",
    ) -> None:
        self._inventory = inventory
        self._payments = payments
        self._notifier = notifier

    def place_order(self, sku: str, amount_cents: int, token: str) -> str:
        self._inventory.reserve(sku)
        charge_id = self._payments.charge(amount_cents, token)
        self._notifier.send(Message("customer", f"Charged {charge_id}"))
        return charge_id
```

## Command

Represent an action as an object so it can be queued, retried, or logged.

```python
from dataclasses import dataclass
from typing import Protocol


class Command(Protocol):
    def execute(self) -> None: ...


@dataclass(frozen=True, slots=True)
class CancelJob:
    repo: JobRepository
    job_id: str

    def execute(self) -> None:
        job = self.repo.get(self.job_id)
        if job is not None:
            self.repo.save(Job(job.id, "cancelled"))
```

## Dependency injection (composition root)

Classes receive typed collaborators; one function assembles them. Clocks and other side-effect sources are injected like any other dependency, so tests stay deterministic.

```python
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone


class JobService:
    """Receives everything it needs; builds and looks up nothing itself."""

    def __init__(
        self,
        repository: JobRepository,
        notifier: Notifier,
        clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    ) -> None:
        self._repository = repository
        self._notifier = notifier
        self._clock = clock


@dataclass(frozen=True, slots=True)
class Settings:
    database_path: str | None  # None means in-memory
    smtp_host: str


def build_job_service(settings: Settings) -> JobService:
    """Composition root: the one place that knows which implementations are used."""
    repository: JobRepository = (
        InMemoryJobRepository()
        if settings.database_path is None
        else SqliteJobRepository.connect(settings.database_path)
    )
    return JobService(repository, EmailNotifier(settings.smtp_host))


def test_service_uses_fakes() -> None:
    service = JobService(InMemoryJobRepository(), RecordingNotifier(), clock=lambda: FIXED_NOW)
    ...
```

The service never imports `SqliteJobRepository` or `EmailNotifier`; only `build_job_service` does. Swapping an implementation or testing with a fake touches no business code.
