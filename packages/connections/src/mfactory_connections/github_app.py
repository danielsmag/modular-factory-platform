"""Signing in as a GitHub App: a short-lived JWT, then an installation token for each repository owner.

An App has one installation per owner (a user or an organization), and a token is made for an
installation, so the token for a repository depends on who owns it. ``GitHubAppTokens.token`` asks
GitHub which installation holds the repository, gets that installation's token, and keeps it until five
minutes before it expires. The JWT is signed with the App's private key (RS256) and lives nine minutes.
"""

import base64
import json
import threading
import time
import urllib.error
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Final

from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPrivateKey

from mfactory_connections.base import HttpGet, HttpResponse, json_body, urllib_http
from mfactory_core.github import API_VERSION, GitHubError

JWT_SECONDS: Final = 9 * 60
"""GitHub allows ten minutes at most."""
CLOCK_SKEW_SECONDS: Final = 60
"""The JWT is issued a minute in the past, so a clock that runs ahead of GitHub's is still accepted."""
REFRESH_BEFORE_SECONDS: Final = 5 * 60
AGENT_PERMISSIONS: Final = ("contents", "issues", "pull_requests", "metadata")
"""What an agent's token may read, of what the App was granted."""


@dataclass(frozen=True, slots=True)
class _Installed:
    token: str
    refresh_at: float


class GitHubAppTokens:
    """Installation tokens for one App. One instance keeps the installations and tokens it has found."""

    def __init__(
        self,
        app_id: str,
        private_key: str,
        api_url: str,
        *,
        http: HttpGet = urllib_http,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._app_id = app_id
        self._api = api_url.rstrip("/")
        self._key: RSAPrivateKey = _load_key(private_key)
        self._http = http
        self._clock = clock
        self._installations: dict[str, int] = {}  # owner (lowercase) -> installation id
        self._tokens: dict[int, _Installed] = {}
        self._lock = threading.Lock()

    def token(self, repo: str) -> str:
        """A token for ``repo`` ("owner/name"). Raises GitHubError, saying what to do, when there is none."""
        owner: str = repo.partition("/")[0].lower()
        with self._lock:
            installation: int | None = self._installations.get(owner)
            if installation is None:
                installation = self._installations[owner] = self._find_installation(repo)
            held: _Installed | None = self._tokens.get(installation)
            if held is None or self._clock() >= held.refresh_at:
                held = self._tokens[installation] = self._new_token(repo, installation)
            return held.token

    def narrow_token(self, repo: str) -> str:
        """A new token that only reads, and only ``repo``: what an agent is given. Never kept or used again."""
        found: Any = self._installation(repo)
        granted: dict[str, str] = found.get("permissions", {})
        asked: dict[str, Any] = {
            "repositories": [repo.partition("/")[2]],
            "permissions": {name: "read" for name in AGENT_PERMISSIONS if name in granted},
        }
        path: str = f"/app/installations/{int(found['id'])}/access_tokens"
        return self._call("POST", path, f"a token for {repo}", asked)["token"]

    def installations(self) -> list[str]:
        """The owners the App is installed on (the first hundred), for the connection's Test button."""
        found: Any = self._call("GET", "/app/installations?per_page=100", "the App's installations")
        return sorted(str(i.get("account", {}).get("login", i.get("id"))) for i in found)

    def _find_installation(self, repo: str) -> int:
        return int(self._installation(repo)["id"])

    def _installation(self, repo: str) -> Any:
        try:
            return self._call("GET", f"/repos/{repo}/installation", f"{repo}'s installation")
        except GitHubError as e:
            if e.status == 404:
                raise GitHubError(
                    f"{repo}: the GitHub App is not installed on it (404). Install the App on the repository "
                    "in GitHub, or change the github_default connection",
                    404,
                ) from None
            raise

    def _new_token(self, repo: str, installation: int) -> _Installed:
        try:
            made: Any = self._call("POST", f"/app/installations/{installation}/access_tokens", f"a token for {repo}")
        except GitHubError:
            self._installations.pop(repo.partition("/")[0].lower(), None)  # it may have been removed and added again
            raise
        expires: float = datetime.fromisoformat(made["expires_at"]).timestamp()
        return _Installed(made["token"], expires - REFRESH_BEFORE_SECONDS)

    def _call(self, method: str, path: str, what: str, send: dict[str, Any] | None = None) -> Any:
        headers: dict[str, str] = {
            "Authorization": f"Bearer {self._jwt()}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": API_VERSION,
        }
        body: bytes | None = json_body(send or {}) if method == "POST" else None
        try:
            response: HttpResponse = self._http(self._api + path, {"User-Agent": "mfactory-platform", **headers}, body)
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            raise GitHubError(f"could not reach {self._api}: {getattr(e, 'reason', e)}") from None
        if response.status == 401:
            raise GitHubError(
                f"GitHub refused the App's key (401) when asked for {what}. "
                "Check app_id and private_key in the github_default connection",
                401,
            )
        if not 200 <= response.status < 300:
            raise GitHubError(f"GitHub answered {response.status} when asked for {what}", response.status)
        return json.loads(response.body)

    def _jwt(self) -> str:
        now: int = int(self._clock())
        header: dict[str, str] = {"alg": "RS256", "typ": "JWT"}
        claims: dict[str, str | int] = {"iat": now - CLOCK_SKEW_SECONDS, "exp": now + JWT_SECONDS, "iss": self._app_id}
        signing: str = f"{_b64(json.dumps(header).encode())}.{_b64(json.dumps(claims).encode())}"
        signature: bytes = self._key.sign(signing.encode(), padding.PKCS1v15(), hashes.SHA256())
        return f"{signing}.{_b64(signature)}"


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _load_key(pem: str) -> RSAPrivateKey:
    """The App's private key. A ``\\n`` typed as two characters, as an environment variable has it, is a new line."""
    try:
        key = serialization.load_pem_private_key(pem.replace("\\n", "\n").strip().encode(), password=None)
    except (ValueError, TypeError, UnsupportedAlgorithm):
        raise GitHubError("the GitHub App's private_key is not a PEM key: paste the .pem file's whole text") from None
    if not isinstance(key, RSAPrivateKey):
        raise GitHubError("the GitHub App's private_key is not an RSA key: use the .pem file GitHub made")
    return key
