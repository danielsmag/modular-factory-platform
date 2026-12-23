"""Talking to the running platform's API: report an eval run, deploy an agent, read what is deployed.

The address is ``MFACTORY_API_URL``, ``http://127.0.0.1:4747`` unless it is set: the port the compose file
publishes. Writes carry the header ``X-Requested-By: mfactory`` the API requires. A platform with sign-in on takes the
user ``MFACTORY_USERNAME`` and ``MFACTORY_PASSWORD``.
"""

import json
import urllib.error
import urllib.request
from collections.abc import Mapping
from dataclasses import dataclass
from http.cookiejar import CookieJar
from typing import Any, Final, Protocol

from mfactory_agents import EvalReport
from mfactory_agents.records import report_to_dict
from mfactory_core.errors import FactoryError

URL_ENV: Final = "MFACTORY_API_URL"
DEFAULT_URL: Final = "http://127.0.0.1:4747"
USERNAME_ENV: Final = "MFACTORY_USERNAME"
PASSWORD_ENV: Final = "MFACTORY_PASSWORD"
UNRELEASED: Final = frozenset({"", "0.0.0", "dev"})
"""The versions of a checkout and of a local image: not a release, so there is nothing to compare."""
_TIMEOUT_SECONDS: Final = 30
_LIST_TIMEOUT_SECONDS: Final = 5  # `agents list` asks in passing, and must not hang when nothing answers


class PlatformError(FactoryError):
    """The platform cannot be reached, or refused the request."""


@dataclass(frozen=True, slots=True)
class Deployed:
    """An agent's latest deployment, as the platform reports it."""

    version: int
    content_hash: str


@dataclass(frozen=True, slots=True)
class DeployOutcome:
    version: int
    changed: bool
    """False when the draft matched its latest deployment, so nothing new was stored."""
    eval_run: int | None


class PlatformApi(Protocol):
    """The platform as the CLI uses it. A test passes a fake."""

    def post_run(self, report: EvalReport) -> int:
        """Store an eval run. Returns its id."""
        ...

    def deploy(self, name: str, eval_run: int | None) -> DeployOutcome: ...

    def deployed(self) -> dict[str, Deployed]:
        """The latest deployment of each deployed agent. Raises PlatformError when the platform does not answer."""
        ...

    def version(self) -> str:
        """The platform's release version (``0.22.0``), or ``dev`` for a local image."""
        ...


def version_warning(cli: str, platform: str) -> str | None:
    """A sentence when this CLI and the platform are different releases, else None.

    The two ship the same default agents, so a different release can give an agent that extends one a
    different content hash, and then the platform refuses an eval run made here.
    """
    if cli in UNRELEASED or platform in UNRELEASED or cli == platform:
        return None
    return (
        f"mfactory-cli is {cli} but the platform is {platform}. Their default agents can differ, and then a "
        f"deploy refuses the eval run made here. Install the platform's version: pip install mfactory-cli=={platform}"
    )


def _refusal(error: urllib.error.HTTPError) -> str:
    """What the API said: its ``detail``, and the problems it listed when it listed any."""
    try:
        detail: Any = json.loads(error.read())["detail"]
    except (ValueError, KeyError, TypeError):
        return error.reason
    if isinstance(detail, dict):
        problems: list[str] = [f"\n  {problem}" for problem in detail.get("problems", ())]
        return f"{detail.get('message', error.reason)}{''.join(problems)}"
    return str(detail)


class HttpPlatformApi:
    def __init__(self, url: str, username: str = "", password: str = "") -> None:
        if not url.startswith(("http://", "https://")):
            raise PlatformError(f"{URL_ENV} must start with http:// or https://, not {url!r}")
        self._url: str = url.rstrip("/")
        self._username: str = username
        self._password: str = password
        self._signed_in: bool = False
        self._opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(CookieJar()))

    def _call(
        self, method: str, path: str, body: Mapping[str, Any] | None = None, timeout: float = _TIMEOUT_SECONDS
    ) -> Any:
        if self._username and not self._signed_in and path != "/api/v1/health":
            self._signed_in = True  # before the call, which would otherwise sign in first
            self._call("POST", "/api/v1/auth/login", {"username": self._username, "password": self._password}, timeout)
        request = urllib.request.Request(  # noqa: S310 - the scheme was checked in __init__
            f"{self._url}{path}",
            data=None if body is None else json.dumps(body).encode(),
            method=method,
            headers={"X-Requested-By": "mfactory", "Content-Type": "application/json"},
        )
        try:
            with self._opener.open(request, timeout=timeout) as response:
                return json.loads(response.read())
        except urllib.error.HTTPError as e:  # before URLError, which it extends
            hint: str = f". Set {USERNAME_ENV} and {PASSWORD_ENV}" if e.code == 401 and not self._username else ""
            raise PlatformError(f"{method} {path}: {e.code} {_refusal(e)}{hint}") from None
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            reason: object = getattr(e, "reason", e)
            raise PlatformError(
                f"the platform at {self._url} does not answer ({reason}). Start it with `docker compose up -d`, "
                f"or set {URL_ENV}"
            ) from None

    def post_run(self, report: EvalReport) -> int:
        return int(self._call("POST", "/api/v1/evals", report_to_dict(report))["id"])

    def deploy(self, name: str, eval_run: int | None) -> DeployOutcome:
        answer: Any = self._call("POST", f"/api/v1/agents/{name}/deploy", {"eval_run": eval_run})
        deployment: Mapping[str, Any] = answer["deployment"]
        return DeployOutcome(int(deployment["version"]), bool(answer["changed"]), deployment["eval_run_id"])

    def version(self) -> str:
        return str(self._call("GET", "/api/v1/health", timeout=_LIST_TIMEOUT_SECONDS)["version"])

    def deployed(self) -> dict[str, Deployed]:
        answer: Any = self._call("GET", "/api/v1/agents", timeout=_LIST_TIMEOUT_SECONDS)
        return {
            agent["name"]: Deployed(int(agent["deployed"]["version"]), str(agent["deployed"]["content_hash"]))
            for agent in answer["agents"]
            if agent["deployed"] is not None
        }
