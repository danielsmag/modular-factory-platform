"""Slack: a bot token, for notifications."""

import json
from typing import ClassVar

from mfactory_connections.base import Connection, Field, HttpGet, TestResult


class SlackConnection(Connection):
    conn_type: ClassVar[str] = "slack"
    label: ClassVar[str] = "Slack"
    fields: ClassVar[tuple[Field, ...]] = (
        Field("token", "Bot token", secret=True, required=True, help="xoxb-..."),
        Field("channel", "Default channel", help="#factory"),
    )

    def test(self, http: HttpGet) -> TestResult:
        url: str = "https://slack.com/api/auth.test"
        try:
            response = http(
                url, {"Authorization": f"Bearer {self.value('token')}", "User-Agent": "mfactory-platform"}, b""
            )
        except OSError as e:
            return TestResult(False, f"could not reach {url}: {e}")
        # auth.test answers 200 even for a bad token; the body says whether it worked.
        body: object = json.loads(response.body or b"{}") if response.status == 200 else {}
        if isinstance(body, dict) and body.get("ok"):
            return TestResult(True, f"Slack accepted the token for {body.get('team', 'the workspace')}")
        error: object = body.get("error") if isinstance(body, dict) else None
        return TestResult(False, f"Slack refused the token: {error or response.status}")
