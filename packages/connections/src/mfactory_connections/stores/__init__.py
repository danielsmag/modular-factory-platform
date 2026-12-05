"""The connection stores. Importing this package registers each one; a new store is a new module here."""

from mfactory_connections.stores.aws import AwsSecretsManagerStore
from mfactory_connections.stores.base import STORE_KINDS, ConnectionStore, ReadOnlyStoreError, StoreContext
from mfactory_connections.stores.env import EnvStore
from mfactory_connections.stores.postgres import PostgresStore

__all__ = [
    "STORE_KINDS",
    "AwsSecretsManagerStore",
    "ConnectionStore",
    "EnvStore",
    "PostgresStore",
    "ReadOnlyStoreError",
    "StoreContext",
]
