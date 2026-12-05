"""Settings, read from the environment once at startup."""

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Self

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 4747
# The dashboard's server answers only these hosts, so a page on another origin cannot read it
# through DNS rebinding. nginx and the Vite proxy both send one of them.
LOCAL_HOSTS: tuple[str, ...] = ("127.0.0.1", "localhost")


@dataclass(frozen=True, slots=True)
class Settings:
    host: str = DEFAULT_HOST
    port: int = DEFAULT_PORT
    allowed_hosts: tuple[str, ...] = LOCAL_HOSTS
    repo: Path | None = None
    """The project the dashboard shows, read from its files. None: an empty workspace."""
    home: Path | None = None
    web_dir: Path | None = None
    """A built web page (``web/dist``) to serve at ``/`` along with the API, as ``mfactory start`` does."""
    """The home repository whose projects the dashboard shows, read from GitHub. It wins over ``repo``."""

    @classmethod
    def from_env(cls, values: Mapping[str, str]) -> Self:
        """Build settings from MFACTORY_API_HOST, _PORT, _ALLOWED_HOSTS, _REPO, _WEB_DIR, and MFACTORY_HOME."""
        hosts = values.get("MFACTORY_API_ALLOWED_HOSTS")
        repo = values.get("MFACTORY_API_REPO")
        home = values.get("MFACTORY_HOME")
        web_dir = values.get("MFACTORY_API_WEB_DIR")
        return cls(
            host=values.get("MFACTORY_API_HOST", DEFAULT_HOST),
            port=int(values.get("MFACTORY_API_PORT", DEFAULT_PORT)),
            allowed_hosts=tuple(h.strip() for h in hosts.split(",") if h.strip()) if hosts else LOCAL_HOSTS,
            repo=Path(repo).expanduser().resolve() if repo else None,
            home=Path(home).expanduser().resolve() if home else None,
            web_dir=Path(web_dir).expanduser().resolve() if web_dir else None,
        )
