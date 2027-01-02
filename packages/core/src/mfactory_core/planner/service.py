"""Asking the planner: what the page's routes and the MCP tools do with its messages.

A conversation is only its owner's, and goes on only where it began: what a coding tool sends never gets into a chat,
where the planner may change jobs.
"""

from collections.abc import Mapping
from typing import Final

from mfactory_core.planner.messages import (
    MAX_MESSAGE_CHARS,
    Conversation,
    Message,
    MessageSource,
    PlannerError,
    PlannerNotFoundError,
    PlannerStore,
    PlannerStoreError,
)
from mfactory_core.planner.tasks import known_zone
from mfactory_core.redact import Redactor
from mfactory_core.users import People, User, Viewer, viewer_of

MAX_CONTEXT_CHARS: Final = 300


def asker(people: People | None, project_teams: Mapping[str, str] | None, username: str) -> Viewer:
    """Who the planner answers as: the person who asked, with the rights they have now and not when they asked.

    ``people`` is None with sign-in off, and then it sees everything, as the page does. With sign-in on, a message
    with no active user behind it is refused: it must not fall back to seeing everything.
    """
    if people is None:
        return viewer_of(None, project_teams, None)
    user: User | None = people.active(username) if username else None
    if user is None:
        raise PlannerError("whoever asked this is not an active user any more")
    return viewer_of(people, project_teams, user)


class PlannerService:
    def __init__(self, store: PlannerStore | None, *, enabled: bool = True, redact: Redactor | None = None) -> None:
        """``store`` is None without a database. ``redact`` masks the secrets in a message before it is kept."""
        self._store = store
        self._enabled = enabled
        self._redact: Redactor = redact or Redactor()

    @property
    def error(self) -> str | None:
        """Why the planner cannot be asked at all. None when it can."""
        if not self._enabled:
            return "the planner is off: [planner] enabled in platform.toml"
        return None if self._store is not None else "the planner needs the platform database"

    def _ready(self) -> PlannerStore:
        if self._store is None or self.error is not None:
            raise PlannerStoreError(self.error or "")
        return self._store

    def ask(
        self,
        username: str,
        question: str,
        context: str = "",
        conversation: int | None = None,
        tz: str = "",
        source: MessageSource = "chat",
    ) -> Message:
        """Keep a message for a worker to answer. With ``conversation`` it goes on with that one of the user's. ``tz``
        is their time zone; one that does not exist is left out. ``source`` is the way in, which decides what
        the planner may do: the caller sets it, and never the person."""
        store: PlannerStore = self._ready()
        text: str = question.strip()
        if not text:
            raise PlannerError("a message needs some text")
        if len(text) > MAX_MESSAGE_CHARS:
            raise PlannerError(f"a message has at most {MAX_MESSAGE_CHARS} characters, and this one has {len(text)}")
        if conversation is not None:
            self.conversation(username, conversation, source)
        zone: str = tz if tz and known_zone(tz) else ""
        about: str = context.strip()[:MAX_CONTEXT_CHARS]
        return store.ask(username, self._redact(text), about, conversation, zone, source)

    def message(self, username: str, message_id: int, source: MessageSource) -> Message:
        """One message of the user's, from that way in."""
        found: Message | None = self._ready().message(message_id)
        if found is None or found.username != username or found.source != source:
            raise PlannerNotFoundError(f"there is no message {message_id}")
        return found

    def conversation(
        self, username: str, conversation: int, source: MessageSource = "chat"
    ) -> list[Message]:
        """The messages of one of the user's conversations, oldest first."""
        found: list[Message] = self._ready().conversation(conversation)
        if not found or found[0].username != username or found[0].source != source:
            raise PlannerNotFoundError(f"there is no conversation {conversation}")
        return found

    def conversations(self, username: str) -> list[Conversation]:
        return self._ready().conversations(username)
