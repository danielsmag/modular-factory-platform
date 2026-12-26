"""Whose issues become jobs, when ``[issues] authors`` is not ``anyone``.

``AuthorGate`` lets through the issue of an author whose account is linked to a user (of the project's team, for
``team``). Another author's issue gets one comment that says so, and becomes a job only when an admin of the team
replies ``/mfactory`` after it. It keeps nothing: the issue's own comments say what was asked, and linking the account
later lets the issue through.
"""

from typing import Literal

from mfactory_core.jobs import Ticket
from mfactory_core.jobs.comments import NOT_A_USER, addressed, inert, is_ours
from mfactory_core.projects import Subscription
from mfactory_core.users import Access, People
from mfactory_scheduler.sources import Reply, TicketSource

Authors = Literal["users", "team"]


class AuthorGate:
    def __init__(self, people: People, authors: Authors) -> None:
        self._people = people
        self._authors = authors

    def allows(self, subscription: Subscription, source: TicketSource, ticket: Ticket) -> bool:
        """Whether the issue may become a job now. When not, the issue is told why, once. Raises FactoryError."""
        access: Access | None = self._people.access_of_account(source.name, ticket.ref.author)
        if access is not None and (self._authors == "users" or access.sees(subscription.team, subscription.name)):
            return True
        thread: list[Reply] = source.comments(subscription, ticket.ref.key)
        at: int | None = next((i for i, reply in enumerate(thread) if _refuses(reply)), None)
        if at is None:
            source.reply(subscription, ticket.ref.key, self._refusal(subscription.team))
            return False
        return any(self._starts(subscription, source, reply) for reply in thread[at + 1 :])

    def _starts(self, subscription: Subscription, source: TicketSource, reply: Reply) -> bool:
        if is_ours(reply.body) or addressed(reply.body) is None:
            return False
        access: Access | None = self._people.access_of_account(source.name, reply.author)
        return access is not None and access.manages_team(subscription.team)

    def _refusal(self, team: str) -> str:
        wanted: str = f"a member of team `{team}`" if self._authors == "team" and team else "a user of the platform"
        admin: str = f"An admin of team `{team}`" if team else "An admin of the organization"
        said: str = (
            f"No job was made from this: the account that opened it is not linked to {wanted}. {admin} can start "
            "it with a reply that says `/mfactory`. Linking the account on the platform's Account page starts it too."
        )
        return f"{inert(said)}\n\n{NOT_A_USER}"


def _refuses(reply: Reply) -> bool:
    return is_ours(reply.body) and reply.body.strip().endswith(NOT_A_USER)
