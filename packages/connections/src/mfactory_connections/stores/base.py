"""The store base class: where connections are kept. A new store is one subclass in ``stores/``.

Defining a subclass with a ``kind`` registers it, and ``[connections] stores`` in ``platform.toml``
names the kinds to use, in lookup order. A store builds itself from ``StoreContext`` in
``from_context``, reading its own options (an address, a key) from the environment, so secrets
never sit in ``platform.toml``::

    class VaultStore(ConnectionStore):
        kind = "vault"
        label = "HashiCorp Vault"

        @classmethod
        def from_context(cls, context: StoreContext) -> "VaultStore": ...
        def get(self, conn_id: str) -> Connection | None: ...
        def list(self) -> list[Connection]: ...
        def save(self, connection: Connection) -> None: ...
        def delete(self, conn_id: str) -> bool: ...
"""

from abc import ABC, abstractmethod
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, ClassVar, Self

from mfactory_connections.base import Connection, ConnectionsError

STORE_KINDS: dict[str, type[ConnectionStore]] = {}
"""Every store, by ``kind``. A subclass that sets ``kind`` adds itself."""


@dataclass(frozen=True, slots=True)
class StoreContext:
    env: Mapping[str, str]
    options: Mapping[str, Any] = field(default_factory=dict)
    """The ``[connections]`` settings from ``platform.toml``."""


class ReadOnlyStoreError(ConnectionsError):
    """The store can be read but not written, such as environment variables."""


class ConnectionStore(ABC):
    kind: ClassVar[str]
    label: ClassVar[str]
    writable: ClassVar[bool] = True

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        if "kind" in cls.__dict__:
            if cls.kind in STORE_KINDS:
                raise TypeError(f'connection store "{cls.kind}" is defined twice')
            STORE_KINDS[cls.kind] = cls

    @classmethod
    @abstractmethod
    def from_context(cls, context: StoreContext) -> Self:
        """Build the store. Raise ConnectionsError saying what is missing, such as an address or a key."""

    @abstractmethod
    def get(self, conn_id: str) -> Connection | None: ...

    @abstractmethod
    def list(self) -> list[Connection]: ...

    def save(self, connection: Connection) -> None:
        """Create the connection, or replace the one with its id."""
        raise ReadOnlyStoreError(f"{self.label} is read-only: connections cannot be saved there")

    def delete(self, conn_id: str) -> bool:
        """Remove the connection. False when the store has none with that id."""
        raise ReadOnlyStoreError(f"{self.label} is read-only: connections cannot be deleted there")
