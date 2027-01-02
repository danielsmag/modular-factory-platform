"""Connections: the base class and its types, the stores, and the lookup order across them."""

import base64
import json
import os
import threading
from collections.abc import Mapping
from dataclasses import replace
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, ClassVar, Self
from urllib.parse import quote

import httpx
import pytest
from botocore.credentials import ReadOnlyCredentials
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from mfactory.sdk import Connection as UserConnection
from mfactory.sdk import ConnectionNotFoundError as UserNotFound
from mfactory.sdk.connections import use_resolver
from mfactory_connections import (
    MASK,
    Connection,
    Connections,
    ConnectionsError,
    ConnectionsState,
    ConnectionStore,
    GitHubAppTokens,
    GitHubConnection,
    GitHubConnectionTokens,
    HttpResponse,
    ModelKeys,
    ReadOnlyStoreError,
    SdkConnections,
    StoreContext,
    generate_key,
)
from mfactory_connections.a2a import RemoteAddress, RemoteAgent, SdkA2AClient
from mfactory_connections.agentcore import SESSION_HEADER, AgentCoreAuth
from mfactory_connections.remote_address import remote_address
from mfactory_connections.stores import AwsSecretsManagerStore, EnvStore, PostgresStore
from mfactory_core.github import GitHubError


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
    with pytest.raises(ConnectionsError, match="the jira connection needs email, token"):
        Connection.from_record("x", {"conn_type": "jira", "values": {"url": "u"}})

    seen: list[tuple[str, Mapping[str, str]]] = []

    def http(url: str, headers: Mapping[str, str], body: bytes | None) -> HttpResponse:
        seen.append((url, headers))
        return HttpResponse(200, b"{}")

    assert service.test("github_default", http).ok
    [(url, headers)] = seen
    assert (url, headers["Authorization"]) == ("https://api.github.com/user", "Bearer from-env")


def test_a_repository_reads_with_the_github_connection_its_project_names() -> None:
    memory = MemoryStore()
    service = Connections({"memory": memory}, default="memory")
    service.save(GitHubConnection("github_default", {"token": "default-token"}))
    service.save(GitHubConnection("github_acme", {"token": "acme-token"}))
    named: dict[str, str] = {"acme/web": "github_acme", "acme/old": "github_gone"}
    tokens = GitHubConnectionTokens(ConnectionsState(service), conn_id_for=named.get)

    web, solo = tokens("acme/web"), tokens("solo/app")  # solo names none
    assert (web and web.value, solo and solo.value) == ("acme-token", "default-token")
    with pytest.raises(GitHubError, match='its project names the connection "github_gone", which does not exist'):
        tokens("acme/old")  # refused, never read with github_default


def test_a_model_key_comes_from_the_agent_then_the_project_then_the_default_then_the_environment() -> None:
    service = Connections({"memory": MemoryStore()}, default="memory")
    for conn_id in ("anthropic_default", "anthropic_acme", "anthropic_agent"):
        service.save(Connection.from_record(conn_id, {"conn_type": "anthropic", "values": {"api_key": conn_id}}))
    keys = ModelKeys(ConnectionsState(service), {"ANTHROPIC_API_KEY": "from-env"})

    def key(agent: str | None, project: str | None) -> str | None:
        found = keys.find("anthropic", agent, project)
        return found.api_key if found else None

    assert key("anthropic_agent", "anthropic_acme") == "anthropic_agent"
    assert key(None, "anthropic_acme") == "anthropic_acme"
    assert key(None, None) == "anthropic_default"
    with pytest.raises(ConnectionsError, match='the project names the connection "anthropic_gone"'):
        key(None, "anthropic_gone")  # refused, never run on anthropic_default
    service.delete("anthropic_default")
    assert key(None, None) == "from-env"

    assert "add a connection named openai_default" in keys.advice("openai")
    broken = ModelKeys(ConnectionsState(None, "the postgres store needs MFACTORY_FERNET_KEY"), {})
    assert broken.find("openai") is None and "needs MFACTORY_FERNET_KEY" in broken.advice("openai")


def test_a_github_app_gets_one_installation_token_per_owner_and_asks_again_near_expiry() -> None:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem: str = key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    ).decode()
    now: list[float] = [1_800_000_000.0]
    calls: list[tuple[str, str]] = []
    jwts: list[str] = []

    def http(url: str, headers: Mapping[str, str], body: bytes | None) -> HttpResponse:
        calls.append(("POST" if body else "GET", url.removeprefix("https://api.github.com")))
        jwts.append(headers["Authorization"].removeprefix("Bearer "))
        if url.endswith("/installation"):
            return HttpResponse(200, b'{"id": 7}')
        expires: str = datetime.fromtimestamp(now[0] + 3600, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        return HttpResponse(201, json.dumps({"token": f"ghs_{len(calls)}", "expires_at": expires}).encode())

    tokens = GitHubAppTokens("123", pem, "https://api.github.com", http=http, clock=lambda: now[0])
    assert tokens.token("acme/web") == "ghs_2"
    assert tokens.token("acme/api") == "ghs_2"  # the same owner: nothing is asked again
    assert calls == [("GET", "/repos/acme/web/installation"), ("POST", "/app/installations/7/access_tokens")]

    now[0] += 3000  # ten minutes of life left: kept
    assert tokens.token("acme/web") == "ghs_2"
    now[0] += 400  # inside the last five minutes: a new token, and the installation is not looked up again
    assert tokens.token("acme/web") == "ghs_3"
    assert calls[2:] == [("POST", "/app/installations/7/access_tokens")]

    head, claims, signature = (base64.urlsafe_b64decode(part + "==") for part in jwts[0].split("."))
    assert json.loads(head) == {"alg": "RS256", "typ": "JWT"}
    assert json.loads(claims)["iss"] == "123" and json.loads(claims)["exp"] - 1_800_000_000 <= 600
    key.public_key().verify(signature, jwts[0].rpartition(".")[0].encode(), padding.PKCS1v15(), hashes.SHA256())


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
    assert head == "0031"
    revision = script.get_revision("0001")
    assert revision is not None and "mfactory_connections" in Path(revision.path).read_text()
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


def test_user_code_reads_a_connection_from_the_environment_or_the_platform(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MFACTORY_CONN_TICKETS", json.dumps({"conn_type": "http", "host": "https://laptop"}))
    assert UserConnection.get("tickets").value("host") == "https://laptop"  # mfactory-cli eval, a user's own test

    web: str = json.dumps({"conn_type": "http", "host": "https://web", "password": "s"})
    platform = EnvStore({"MFACTORY_CONN_TICKETS": web})
    use_resolver(SdkConnections(ConnectionsState(Connections({"env": platform}, "env"))))
    try:
        found = UserConnection.get("tickets")  # the worker: what Settings → Connections holds wins
        assert (found.conn_type, found.value("host"), found.value("password")) == ("http", "https://web", "s")
        with pytest.raises(UserNotFound, match="no connection"):
            UserConnection.get("missing")
    finally:
        use_resolver(None)


def test_a_remote_agents_connection_reads_its_card_and_refuses_one_that_calls_another_host() -> None:
    interface = {"url": "", "protocolBinding": "JSONRPC", "protocolVersion": "1.0"}
    skills = [{"id": "review", "name": "Review", "description": "Reviews a change.", "tags": []}]
    card = {"name": "Security Reviewer", "version": "2.1", "supportedInterfaces": [interface], "skills": skills}
    asked: list[tuple[str, str | None]] = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            asked.append((self.path, self.headers["Authorization"]))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps(card).encode())

        def log_message(self, *args: object) -> None: ...

    service = Connections({"memory": MemoryStore()}, default="memory")
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        url: str = f"http://127.0.0.1:{server.server_port}"
        service.save(Connection.from_record("ciso", {"conn_type": "a2a", "values": {"url": url, "token": "t0ken"}}))

        interface["url"] = f"{url}/rpc"
        assert service.test("ciso").message == "Security Reviewer 2.1 · JSONRPC 1.0 · 1 skill"
        assert asked == [("/.well-known/agent-card.json", "Bearer t0ken")]

        interface["url"] = "https://elsewhere.example.com/rpc"
        refused = service.test("ciso")
        assert not refused.ok and "https://elsewhere.example.com/rpc" in refused.message
        server.shutdown()


def test_an_agentcore_agent_is_asked_at_its_runtimes_address_in_the_session_it_was_sent_in() -> None:
    arn = "arn:aws:bedrock-agentcore:us-west-2:123456789012:runtime/spec-abc"
    calls: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if request.method == "GET":  # the card still says where the container listens
            local = {"url": "http://127.0.0.1:9000/", "preferredTransport": "JSONRPC", "protocolVersion": "0.3.0"}
            return httpx.Response(200, json={"name": "Spec", "version": "1", "skills": [], **local})
        if len(calls) == 2:
            return httpx.Response(409, json={"message": "Session operation in progress, please retry"})
        task = {"kind": "task", "id": "t1", "contextId": "c1", "status": {"state": "working"}}
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": json.loads(request.content)["id"], "result": task})

    async def no_wait(seconds: float) -> None: ...

    values = {"runtime_arn": arn, "access_key_id": "AKIA1", "secret_access_key": "s3cret"}
    address: RemoteAddress = remote_address("spec", "agentcore", values)
    assert address.secrets == ("s3cret",) and "s3cret" not in repr(address)
    credentials = ReadOnlyCredentials("AKIA1", "s3cret", None)
    address = replace(address, auth=AgentCoreAuth(credentials, "us-west-2", no_wait))

    client = SdkA2AClient(httpx.MockTransport(answer))
    agent: RemoteAgent = client.card(address).in_session("session-of-run-1")
    assert client.send(agent, "Write the spec").id == "t1"
    assert client.get(agent, "t1").state == "working"

    base = f"/runtimes/{quote(arn, safe='')}/invocations/"
    paths: list[str] = [call.url.raw_path.decode() for call in calls]
    assert paths == [f"{base}.well-known/agent-card.json?qualifier=DEFAULT", *[f"{base}?qualifier=DEFAULT"] * 3]
    assert {call.url.host for call in calls} == {"bedrock-agentcore.us-west-2.amazonaws.com"}
    assert all("/us-west-2/bedrock-agentcore/aws4_request" in call.headers["Authorization"] for call in calls)
    sessions: list[str] = [call.headers[SESSION_HEADER] for call in calls]
    assert sessions[1:] == ["session-of-run-1"] * 3 and len(sessions[0]) >= 33
