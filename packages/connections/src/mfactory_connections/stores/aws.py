"""Connections in AWS Secrets Manager: one secret per connection, named ``<prefix><conn_id>``.

The secret's value is JSON: ``{"conn_type": "github", "description": "", "values": {"token": "..."}}``.
Credentials and region come from the usual AWS chain (``AWS_PROFILE``, ``AWS_REGION``, a role);
``[connections] aws_region`` and ``aws_prefix`` in ``platform.toml`` override the region and the
prefix (default ``mfactory/connections/``). Needs the ``aws`` extra: ``mfactory-connections[aws]``.
"""

import json
from typing import Any, ClassVar, Final, Self

from mfactory_connections.base import Connection, ConnectionsError
from mfactory_connections.stores.base import ConnectionStore, StoreContext

DEFAULT_PREFIX: Final = "mfactory/connections/"


class AwsSecretsManagerStore(ConnectionStore):
    kind: ClassVar[str] = "aws"
    label: ClassVar[str] = "AWS Secrets Manager"

    def __init__(self, client: Any, prefix: str = DEFAULT_PREFIX) -> None:
        self._client = client
        self._prefix = prefix

    @classmethod
    def from_context(cls, context: StoreContext) -> Self:
        try:
            import boto3  # noqa: PLC0415 - an optional extra, loaded only when the store is used
        except ImportError:
            raise ConnectionsError("the aws store needs boto3: install mfactory-connections[aws]") from None
        region: str = str(context.options.get("aws_region") or "")
        prefix: str = str(context.options.get("aws_prefix") or DEFAULT_PREFIX)
        return cls(boto3.client("secretsmanager", region_name=region or None), prefix)

    def get(self, conn_id: str) -> Connection | None:
        try:
            found: dict[str, Any] = self._client.get_secret_value(SecretId=self._prefix + conn_id)
        except self._client.exceptions.ResourceNotFoundException:
            return None
        return self._open(conn_id, found["SecretString"])

    def list(self) -> list[Connection]:
        out: list[Connection] = []
        for page in self._client.get_paginator("list_secrets").paginate(
            Filters=[{"Key": "name", "Values": [self._prefix]}]
        ):
            for secret in page.get("SecretList", []):
                name: str = secret["Name"]
                if name.startswith(self._prefix) and (found := self.get(name[len(self._prefix) :])) is not None:
                    out.append(found)
        return sorted(out, key=lambda c: c.conn_id)

    def save(self, connection: Connection) -> None:
        name: str = self._prefix + connection.conn_id
        text: str = json.dumps(connection.to_record())
        try:
            self._client.put_secret_value(SecretId=name, SecretString=text)
        except self._client.exceptions.ResourceNotFoundException:
            self._client.create_secret(Name=name, SecretString=text, Description="modular-factory connection")

    def delete(self, conn_id: str) -> bool:
        try:
            # The default recovery window applies, so a deleted connection can be restored in AWS for a while.
            self._client.delete_secret(SecretId=self._prefix + conn_id)
        except self._client.exceptions.ResourceNotFoundException:
            return False
        return True

    def _open(self, conn_id: str, text: str) -> Connection:
        try:
            record: Any = json.loads(text)
        except json.JSONDecodeError as e:
            raise ConnectionsError(f"{self._prefix}{conn_id} in AWS is not JSON: {e}") from e
        return Connection.from_record(conn_id, record if isinstance(record, dict) else {})
