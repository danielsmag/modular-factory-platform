"""Monthly budgets: how many dollars a project, and the whole organization, may spend on models in a calendar month.

What was spent is the sum of the estimated costs kept with each run, each question to an agent and each message to the
planner (``pricing.py``), so it is as good as the prices are. The cost of a model with no known price,
and of an agent that runs elsewhere, is not known: such runs are counted, and not summed. Months are UTC's.

The worker asks ``Budgets.problem`` before it starts a run. A run that has started is left to end, so what is spent can
go a little over the cap.

What a month will cost is expected to be what was spent so far, and for each day that is left the average of the last
seven. It takes no model, so the warning also comes when the budget of the planner itself is used up.
"""

from collections.abc import Callable, Collection, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any, Final, Literal, Protocol

import psycopg

from mfactory_core.db import DatabaseSchema
from mfactory_core.errors import DatabaseError
from mfactory_core.init import DATABASE_ENV
from mfactory_core.jobs.model import JobError
from mfactory_core.projects.model import ProjectNotFoundError
from mfactory_core.users import Viewer

BUDGETS_TABLE: Final = "mfactory_budgets"
ORGANIZATION: Final = ""
"""The ``project`` of the organization's own cap, and of what the planner spends, which is no project's."""
CENT: Final = Decimal("0.01")
MAX_USD: Final = Decimal(1_000_000_000)
PACE_DAYS: Final = 7
"""How many of the last days say how fast money is spent now."""

type Via = Literal["page", "planner"]
"""The way in a cap was set through. ``planner``: a person asked the planner in the chat."""
type Warned = Literal["reached", "expected"]


class BudgetError(JobError):
    """The cap cannot be set so."""


class BudgetNotAllowedError(BudgetError):
    """Only an admin of the organization sets a cap."""


class BudgetStoreError(BudgetError):
    """The budgets cannot be read or written."""


@dataclass(frozen=True, slots=True)
class Cap:
    monthly_usd: Decimal | None
    """None: no cap, as when there never was one."""
    set_by: str = ""
    """The username of who set it, "" with sign-in off."""
    via: Via = "page"
    set_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class Spent:
    usd: Decimal = Decimal(0)
    unpriced: int = 0
    """The runs whose cost is not known, so not in ``usd``: the model has no price or its server does not say how many
    tokens it used, or the agent runs elsewhere."""

    def __add__(self, other: "Spent") -> "Spent":
        return Spent(self.usd + other.usd, self.unpriced + other.unpriced)


@dataclass(frozen=True, slots=True)
class Budget:
    """One cap and how much of it is used this month."""

    project: str
    cap: Cap
    spent: Spent
    expected_usd: Decimal = Decimal(0)
    """What the whole month will cost when it goes on as in the last days."""
    runs_out_at: datetime | None = None
    """When the cap is then reached, or None: not this month, or it is reached already."""

    @property
    def reached(self) -> bool:
        return self.cap.monthly_usd is not None and self.spent.usd >= self.cap.monthly_usd

    @property
    def warning(self) -> Warned | None:
        if self.reached:
            return "reached"
        return None if self.runs_out_at is None else "expected"


@dataclass(frozen=True, slots=True)
class BudgetListing:
    """The budgets as one person sees them."""

    month: datetime
    """When the month began."""
    organization: Budget | None
    """None: only the organization's admin sees it."""
    projects: tuple[Budget, ...]


class BudgetStore(Protocol):
    def caps(self) -> dict[str, Cap]:
        """The present cap of each project that ever had one, and the organization's under ``ORGANIZATION``."""
        ...

    def set_cap(self, project: str, monthly_usd: Decimal | None, by: str, via: Via) -> None:
        """Set a cap, or remove it with None. What it was before is kept."""
        ...

    def spent(self, since: datetime) -> dict[str, Spent]:
        """What the runs that started at ``since`` or later cost, by project. The planner's is ``ORGANIZATION``'s."""
        ...


class PostgresBudgetStore:
    """In the platform's database, like the jobs: a connection is opened per call, and the table comes from Alembic."""

    def __init__(self, url: str) -> None:
        self._url: str = url
        self._schema: DatabaseSchema = DatabaseSchema(url)
        self._ready: bool = False

    @contextmanager
    def _db(self) -> Iterator[psycopg.Connection[Any]]:
        try:
            if not self._ready:
                self._schema.upgrade()
                self._ready = True
            with psycopg.connect(self._url, connect_timeout=5) as db:
                yield db
        except psycopg.OperationalError as e:
            raise BudgetStoreError(
                f"cannot reach the database ({DATABASE_ENV}): {str(e).strip().splitlines()[0]}"
            ) from None
        except DatabaseError as e:
            raise BudgetStoreError(str(e).splitlines()[0]) from None

    def caps(self) -> dict[str, Cap]:
        with self._db() as db:
            rows = db.execute(
                f"""SELECT DISTINCT ON (project) project, monthly_usd, set_by, via, set_at FROM {BUDGETS_TABLE}
                ORDER BY project, id DESC"""
            ).fetchall()
        return {project: Cap(*cap) for project, *cap in rows}

    def set_cap(self, project: str, monthly_usd: Decimal | None, by: str, via: Via) -> None:
        with self._db() as db:
            db.execute(
                f"""INSERT INTO {BUDGETS_TABLE} (org_id, project, monthly_usd, set_by, via)
                SELECT id, %s, %s, %s, %s FROM mfactory_orgs ORDER BY id LIMIT 1""",
                (project, monthly_usd, by, via),
            )

    def spent(self, since: datetime) -> dict[str, Spent]:
        with self._db() as db:
            rows = db.execute(
                """
                SELECT project, COALESCE(sum(cost_usd), 0), count(*) FILTER (WHERE cost_usd IS NULL AND used)
                FROM (
                    SELECT j.project, r.cost_usd,
                        r.input_tokens IS NOT NULL OR r.remote_task IS NOT NULL OR r.status = 'succeeded' AS used
                    FROM mfactory_job_runs r JOIN mfactory_jobs j ON j.id = r.job_id WHERE r.started_at >= %(since)s
                    UNION ALL
                    SELECT j.project, q.cost_usd, q.input_tokens IS NOT NULL OR q.status = 'answered'
                    FROM mfactory_job_questions q JOIN mfactory_jobs j ON j.id = q.job_id
                    WHERE q.started_at >= %(since)s
                    UNION ALL
                    SELECT '', m.cost_usd, m.input_tokens IS NOT NULL OR m.status = 'answered'
                    FROM mfactory_planner_messages m WHERE m.started_at >= %(since)s
                ) AS runs GROUP BY project
                """,
                {"since": since},
            ).fetchall()
        return {project: Spent(usd, unpriced) for project, usd, unpriced in rows}


def budget_store(env: Mapping[str, str]) -> BudgetStore | None:
    """Where the budgets are kept, or None without the platform database."""
    url: str | None = env.get(DATABASE_ENV)
    return PostgresBudgetStore(url) if url else None


class Budgets:
    def __init__(
        self,
        store: BudgetStore | None,
        projects: Callable[[], Collection[str]] = tuple,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        """``store`` is None without a database, and then nothing is capped. ``projects`` names those of the home."""
        self._store = store
        self._projects = projects
        self._clock = clock

    def problem(self, project: str = ORGANIZATION) -> str:
        """Why no run of ``project`` may start now, or "" when one may. Without a project, only the organization's cap
        counts, as for the planner. Raises BudgetStoreError."""
        caps: dict[str, Cap] = {} if self._store is None else self._store.caps()
        if self._store is None or all(caps.get(p, Cap(None)).monthly_usd is None for p in (project, ORGANIZATION)):
            return ""  # most homes: nothing to sum
        month: datetime = self._month()
        spent: dict[str, Spent] = self._store.spent(month)
        raised: str = "An admin of the organization can raise it in Settings, Budgets"
        own = Budget(project, caps.get(project, Cap(None)), spent.get(project, Spent()))
        if project != ORGANIZATION and own.reached:
            return (
                f"{project} has spent ${own.spent.usd:,.2f} of its ${own.cap.monthly_usd:,.2f} budget for "
                f"{month:%B %Y}. {raised}"
            )
        if self._organization(caps, spent).reached:  # without the sums: only its admin sees those
            return f"the organization has reached its budget for {month:%B %Y}. {raised}"
        return ""

    def listing(self, viewer: Viewer) -> BudgetListing:
        """The projects ``viewer`` sees, and the organization for its admin, or for anyone with sign-in off."""
        store: BudgetStore = self._kept
        now, month = self._clock(), self._month()
        caps, spent, lately = store.caps(), store.spent(month), store.spent(now - timedelta(days=PACE_DAYS))
        # A project the home no longer has is part of the organization's sum, so it is listed while it has a part.
        names: set[str] = {*self._projects(), *spent} - {ORGANIZATION}
        rows = (
            _expected(Budget(p, caps.get(p, Cap(None)), spent.get(p, Spent())), lately.get(p, Spent()), now)
            for p in sorted(names)
            if viewer.sees(p)
        )
        whole = _expected(self._organization(caps, spent), sum(lately.values(), Spent()), now)
        return BudgetListing(month, whole if _manages(viewer) else None, tuple(rows))

    def warnings(self, viewer: Viewer) -> list[Budget]:
        """The budgets that are reached, or will be this month, for who can do something about it: an admin.
        One of $0 is left out: whoever set it wanted no agent to start."""
        if self._store is None or not _manages(viewer):
            return []
        if all(cap.monthly_usd is None for cap in self._store.caps().values()):
            return []  # most homes, and the page asks often
        found: BudgetListing = self.listing(viewer)
        every = (*([found.organization] if found.organization else []), *found.projects)
        return sorted((b for b in every if b.warning and b.cap.monthly_usd), key=lambda b: b.warning != "reached")

    def set_cap(self, viewer: Viewer, project: str, monthly_usd: Decimal | None, via: Via = "page") -> None:
        """Set the cap of a project, or of ``ORGANIZATION``. None removes it.

        Raises BudgetNotAllowedError, ProjectNotFoundError, and BudgetError for an amount that is no cap."""
        store: BudgetStore = self._kept
        if not _manages(viewer):
            raise BudgetNotAllowedError("only an admin of the organization may change a budget")
        if project != ORGANIZATION and project not in self._projects():
            raise ProjectNotFoundError(f'no project is named "{project}"')
        if monthly_usd is not None:
            if not 0 <= monthly_usd <= MAX_USD:
                raise BudgetError(f"a budget is from $0 to ${MAX_USD:,}")
            if monthly_usd != monthly_usd.quantize(CENT):
                raise BudgetError("a budget is in dollars and whole cents")
        store.set_cap(project, monthly_usd, "" if viewer.user is None else viewer.user.username, via)

    @property
    def _kept(self) -> BudgetStore:
        if self._store is None:
            raise BudgetStoreError(f"budgets need the platform database: set {DATABASE_ENV}")
        return self._store

    def _month(self) -> datetime:
        return _month_of(self._clock())

    @staticmethod
    def _organization(caps: Mapping[str, Cap], spent: Mapping[str, Spent]) -> Budget:
        return Budget(ORGANIZATION, caps.get(ORGANIZATION, Cap(None)), sum(spent.values(), Spent()))


def _month_of(now: datetime) -> datetime:
    return now.astimezone(UTC).replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def _manages(viewer: Viewer) -> bool:
    """The organization's admin, or anyone with sign-in off."""
    return viewer.access is None or viewer.access.user.org_admin


def _expected(budget: Budget, lately: Spent, now: datetime) -> Budget:
    """``budget`` with what the month will cost. ``lately`` is what was spent in the last ``PACE_DAYS``."""
    end: datetime = (_month_of(now) + timedelta(days=32)).replace(day=1)
    day: Decimal = lately.usd / PACE_DAYS
    days_left = Decimal((end - now) / timedelta(days=1))
    expected: Decimal = budget.spent.usd + day * days_left
    cap: Decimal | None = budget.cap.monthly_usd
    runs_out: datetime | None = None
    if cap is not None and budget.spent.usd < cap <= expected:
        runs_out = now + timedelta(days=float((cap - budget.spent.usd) / day))
    return replace(budget, expected_usd=expected.quantize(CENT), runs_out_at=runs_out)


def budget_row(budget: Budget) -> dict[str, Any]:
    """A budget as the page's routes and the planner give it."""
    cap: Cap = budget.cap
    return {
        "project": budget.project,
        "spent_usd": float(budget.spent.usd),
        "expected_usd": float(budget.expected_usd),
        "unpriced": budget.spent.unpriced,
        "monthly_usd": None if cap.monthly_usd is None else float(cap.monthly_usd),
        "warning": budget.warning,
        "runs_out_at": None if budget.runs_out_at is None else budget.runs_out_at.isoformat(),
        "set_by": cap.set_by,
        "via": cap.via,
        "set_at": None if cap.set_at is None else cap.set_at.isoformat(),
    }


def listing_json(found: BudgetListing) -> dict[str, Any]:
    return {
        "month": f"{found.month:%Y-%m}",
        "organization": None if found.organization is None else budget_row(found.organization),
        "projects": [budget_row(budget) for budget in found.projects],
    }
