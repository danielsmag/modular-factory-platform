"""Which project a Jira ticket is for. A ticket does not say which repository it is about, and a Jira project may be
about several, or none.

``TicketRouter`` goes by, in this order: a label ``project:<name>`` on the ticket; the only project there is; the
reporter's answer to a question it writes on the ticket, once. A reply that is no project's name gets one answer that
says so. It keeps nothing: the ticket's own comments say what was asked and what was read, so a restart asks nothing
twice.
"""

from collections.abc import Collection, Mapping
from typing import Final

from mfactory_core.jira import JiraTicket
from mfactory_core.jobs.comments import WHICH_PROJECT, inert, is_ours, reply_to, was_read
from mfactory_scheduler.sources import JiraSource, Reply

LABEL_PREFIX: Final = "project:"
"""Starts the label that names a ticket's project: ``project:shop``."""
MAX_NAMES: Final = 50
"""The most projects a question lists."""


class TicketRouter:
    def __init__(self, jira: JiraSource) -> None:
        self._jira = jira

    def project(self, ticket: JiraTicket, projects: Collection[str]) -> str | None:
        """The name of the project the ticket is for, or None until someone says. Raises JiraError."""
        names: dict[str, str] = {name.lower(): name for name in projects}
        given: set[str] = {
            label.lower().removeprefix(LABEL_PREFIX)
            for label in ticket.labels
            if label.lower().startswith(LABEL_PREFIX)
        }
        if len(given) == 1 and (named := names.get(next(iter(given)))) is not None:
            return named
        if not given and len(names) == 1:
            return next(iter(names.values()))
        return self._asked(ticket, names)

    def _asked(self, ticket: JiraTicket, names: Mapping[str, str]) -> str | None:
        thread: list[Reply] = self._jira.thread(ticket.key)
        at: int | None = next((i for i, reply in enumerate(thread) if _asks(reply)), None)
        if at is None:
            self._jira.say(ticket.key, _question(names))
            return None
        done: set[int | None] = {was_read(reply.body) for reply in thread}
        for reply in thread[at + 1 :]:
            if not ticket.reporter or reply.author != ticket.reporter or is_ours(reply.body) or not reply.body.strip():
                continue
            named: str | None = names.get(_name_in(reply.body))
            if named is not None:
                return named
            if reply.id not in done:
                self._jira.say(ticket.key, reply_to(reply.id, f"That is not the name of a project. {_choose(names)}"))
        return None


def _asks(reply: Reply) -> bool:
    return is_ours(reply.body) and reply.body.strip().endswith(WHICH_PROJECT)


def _name_in(body: str) -> str:
    """The project a reply names when it says nothing else: ``shop``, ``Shop.``, ``project:shop``. Guessing one out of a
    sentence could start work in the wrong repository."""
    return body.strip().strip("`\"'.!").lower().removeprefix(LABEL_PREFIX).strip()


def _question(names: Mapping[str, str]) -> str:
    return f"**Which project is this ticket for?**\n\n{_choose(names)}\n\n{WHICH_PROJECT}"


def _choose(names: Mapping[str, str]) -> str:
    listed: list[str] = sorted(names.values())
    more: str = f", and {len(listed) - MAX_NAMES} more" if len(listed) > MAX_NAMES else ""
    choices: str = ", ".join(f"`{name}`" for name in listed[:MAX_NAMES]) + more
    return inert(
        f"Reply with just its name, as the ticket's reporter, or put the label `{LABEL_PREFIX}<name>` on the ticket. "
        f"No work starts until then. The projects are: {choices}."
    )
