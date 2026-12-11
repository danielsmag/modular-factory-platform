"""Connections: the base class and its types, the stores, and the lookup order across them."""

import json
import os
from collections.abc import Mapping
from pathlib import Path
from typing import Any, ClassVar, Self

import pytest

from mfactory_connections import (
    MASK,
    Connection,
    Connections,
    ConnectionsError,
    ConnectionStore,
    GitHubConnection,
    HttpResponse,
    ReadOnlyStoreError,
    StoreContext,
    generate_key,
)
from mfactory_connections.stores import AwsSecretsManagerStore, EnvStore, PostgresStore


class MemoryStore(ConnectionStore):
    """A store is one subclass: this is all a new one needs."""

    kind: ClassVar[str] = "memory"
    label: ClassVar[str] = "Memory"

    def __init__(self) -> None:
        self.records: dict[str, dict[str, Any]] = {}

    @classmethod
    def from_context(cls, context: StoreContext) -> Self:
        return cls()

    def get(self, conn_id: str) -> Connection | None:
        record = self.records.get(conn_id)
        return None if record is None else Connection.from_record(conn_id, record)

    def list(self) -> list[Connection]:
        return [Connection.from_record(conn_id, r) for conn_id, r in sorted(self.records.items())]

    def save(self, connection: Connection) -> None:
        self.records[connection.conn_id] = connection.to_record()

    def delete(self, conn_id: str) -> bool:
        return self.records.pop(conn_id, None) is not None


def test_connections_are_looked_up_in_order_and_secrets_never_shown() -> None:
    env = {"MFACTORY_CONN_GITHUB_DEFAULT": '{"conn_type": "github", "token": "from-env"}'}
    memory = MemoryStore()
    service = Connections({"env": EnvStore(env), "memory": memory}, default="memory")

    service.save(GitHubConnection("github_default", {"token": "from-memory"}))
    service.save(
        Connection.from_record(
            "jira_main",
            {"conn_type": "jira", "values": {"url": "https://a.atlassian.net", "email": "a@b.c", "token": "t"}},
        )
    )
    assert [(item.connection.conn_id, item.store) for item in service.list()] == [
        ("github_default", "env"),
        ("jira_main", "memory"),
    ]
    github = service.get("github_default")
    assert isinstance(github, GitHubConnection) and github.token == "from-env"  # env is asked first
    assert github.public()["values"] == {"token": MASK, "api_url": "https://api.github.com"}
    assert "from-env" not in repr(github)

    edited = service.get("jira_main").with_values({"token": MASK, "email": "c@d.e"})  # the web sends *** back unchanged
    assert (edited.value("token"), edited.value("email")) == ("t", "c@d.e")

    assert service.delete("github_default") == "memory"  # the first writable store that has it
    with pytest.raises(ReadOnlyStoreError, match="comes from Environment variables, which is read-only"):
        service.delete("github_default")
    with pytest.raises(ConnectionsError, match="a jira connection needs email, token"):
        Connection.from_record("x", {"conn_type": "jira", "values": {"url": "u"}})

    seen: list[tuple[str, Mapping[str, str]]] = []

    def http(url: str, headers: Mapping[str, str], body: bytes | None) -> HttpResponse:
        seen.append((url, headers))
        return HttpResponse(200, b"{}")

    assert service.test("github_default", http).ok
    [(url, headers)] = seen
    assert (url, headers["Authorization"]) == ("https://api.github.com/user", "Bearer from-env")


def test_the_aws_store_keeps_one_secret_per_connection() -> None:
    class NotFound(Exception):
        pass

    class FakeSecretsManager:
        exceptions = type("Exceptions", (), {"ResourceNotFoundException": NotFound})

        def __init__(self) -> None:
            self.secrets: dict[str, str] = {}

        def get_secret_value(self, SecretId: str) -> dict[str, str]:  # noqa: N803 - boto3's names
            if SecretId not in self.secrets:
                raise NotFound
            return {"SecretString": self.secrets[SecretId]}

        def put_secret_value(self, SecretId: str, SecretString: str) -> None:  # noqa: N803
            if SecretId not in self.secrets:
                raise NotFound
            self.secrets[SecretId] = SecretString

        def create_secret(self, Name: str, SecretString: str, Description: str) -> None:  # noqa: N803
            self.secrets[Name] = SecretString

        def delete_secret(self, SecretId: str) -> None:  # noqa: N803
            del self.secrets[SecretId]

        def get_paginator(self, name: str) -> Any:
            secrets = self.secrets
            return type("P", (), {"paginate": lambda _, Filters: [{"SecretList": [{"Name": n} for n in secrets]}]})()

    client = FakeSecretsManager()
    store = AwsSecretsManagerStore(client, prefix="team/")
    store.save(GitHubConnection("github_default", {"token": "t1"}))
    store.save(GitHubConnection("github_default", {"token": "t2"}))  # replaces
    assert json.loads(client.secrets["team/github_default"])["values"]["token"] == "t2"
    assert [c.conn_id for c in store.list()] == ["github_default"]
    assert store.delete("github_default") and store.get("github_default") is None


def test_the_connections_schema_is_an_alembic_revision() -> None:
    from alembic.script import ScriptDirectory

    from mfactory_core.db import script_location, sqlalchemy_url

    script: ScriptDirectory = ScriptDirectory(script_location())
    head: str | None = script.get_current_head()
    assert head == "0002"
    for revision_id, table in (("0001", "mfactory_connections"), ("0002", "mfactory_agent_deployments")):
        revision = script.get_revision(revision_id)
        assert revision is not None and table in Path(revision.path).read_text()
    assert sqlalchemy_url("postgresql://mfactory:secret@127.0.0.1:5432/mfactory") == (
        "postgresql+psycopg://mfactory:secret@127.0.0.1:5432/mfactory"
    )


@pytest.mark.skipif(not os.environ.get("MFACTORY_TEST_DATABASE_URL"), reason="set MFACTORY_TEST_DATABASE_URL to run")
def test_the_postgres_store_encrypts_each_connection() -> None:
    url: str = os.environ["MFACTORY_TEST_DATABASE_URL"]
    key: str = generate_key()
    store = PostgresStore.from_context(StoreContext({"MFACTORY_DATABASE_URL": url, "MFACTORY_FERNET_KEY": key}))
    store.save(GitHubConnection("test_conn", {"token": "plain-secret"}, description="a test"))
    try:
        found = store.get("test_conn")
        assert isinstance(found, GitHubConnection) and found.token == "plain-secret" and found.description == "a test"
        other = PostgresStore.from_context(
            StoreContext({"MFACTORY_DATABASE_URL": url, "MFACTORY_FERNET_KEY": generate_key()})
        )
        with pytest.raises(ConnectionsError, match="not the key it was saved with"):
            other.get("test_conn")
    finally:
        assert store.delete("test_conn")
