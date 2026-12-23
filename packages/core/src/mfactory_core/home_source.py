"""The dashboard for a home repository: one project per subscription, read from GitHub.

Each row is the project's pipes and settings, read from its ``factory/`` as downloaded at the tip of
its branch (``mfactory_core.mirror``), plus what the subscription says: its repository, org, tags,
teams and owners. A repository that cannot be read shows its error; the others still show.
Problems with the subscription files themselves go in the answer's ``problems``.
"""

import threading
import time
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path
from typing import Any, Final

from mfactory_core.bundles import Bundle
from mfactory_core.dashboard import Planner, ProjectError, ProjectNotFoundError, Projects, Queue
from mfactory_core.factory_files import read_factory_file
from mfactory_core.github import GitHubError, HttpGitHubClient, Token, find_token
from mfactory_core.home import PlatformSettings, load_platform_settings
from mfactory_core.mirror import Mirrored, RepoMirror
from mfactory_core.pipes import Pipeline
from mfactory_core.projects import FOLDER, ProjectLoader, Subscription, build_project_loader
from mfactory_core.repo_source import ProjectRows, empty_row

CACHE: Final = ".cache/repos"  # in the home repository, git-ignored
NO_TOKEN: Final = (
    "No GitHub token: only public repositories can be read, and GitHub allows 60 requests an hour. "
    "Add a github_default connection in Settings, set MFACTORY_GITHUB_TOKEN, or log in with `gh auth login`."
)


class HomeDashboardSource:
    """Every project the home repository follows. No queue and no planner findings yet."""

    def __init__(
        self,
        home: Path,
        mirror: RepoMirror,
        *,
        refresh_seconds: float,
        loader: ProjectLoader | None = None,
        rows: ProjectRows | None = None,
        token: Callable[[str], Token] | None = None,
    ) -> None:
        self._home = home
        self._mirror = mirror
        self._refresh = refresh_seconds
        self._loader: ProjectLoader = loader or build_project_loader(home)
        self._rows: ProjectRows = rows or ProjectRows()
        self._token = token
        # The page polls from several threads; one reader at a time keeps the copies and caches whole.
        self._lock = threading.Lock()

    def projects(self) -> Projects:
        with self._lock:
            found = self._loader.load(self._home / FOLDER, self._home)
            rows: list[dict[str, Any]] = [
                self._row(s, found.bundles.bundles.get(s.bundle or "")) for s in found.subscriptions.values()
            ]
            notices: list[str] = [NO_TOKEN] if self._reads_anonymously(found.subscriptions.values()) else []
            # A bundle's pipe problems are reported here once, not on each project of the bundle.
            bundled: list[str] = [
                problem for b in found.bundles.bundles.values() for problem in self._rows.bundle_pipes.load(b).problems
            ]
            return Projects(projects=rows, problems=[*notices, *found.problems, *bundled])

    def queue(self) -> Queue:
        return Queue()

    def planner(self) -> Planner:
        return Planner()

    def file(self, project: str, path: str) -> bytes | None:
        """A file from the project's copy of ``factory/``, the same copy its row was read from."""
        with self._lock:
            found = self._loader.load(self._home / FOLDER, self._home)
            subscription: Subscription | None = found.subscriptions.get(project)
            if subscription is None:
                return None
            try:
                mirrored: Mirrored = self._mirror.get(subscription.repo, subscription.branch, max_age=self._refresh)
            except (GitHubError, OSError):
                return None
            return read_factory_file(mirrored.root, path)

    def project_teams(self) -> dict[str, str]:
        with self._lock:
            found = self._loader.load(self._home / FOLDER, self._home)
            return {name: subscription.team for name, subscription in found.subscriptions.items()}

    def repo(self, project: str) -> str:
        with self._lock:
            found = self._loader.load(self._home / FOLDER, self._home)
            subscription: Subscription | None = found.subscriptions.get(project)
            if subscription is None:
                known: str = ", ".join(found.subscriptions) or "none"
                raise ProjectNotFoundError(f'no project is named "{project}". Projects: {known}')
            return subscription.repo

    def pipeline(self, project: str, name: str | None = None) -> Pipeline:
        """The pipe from the project's copy of ``factory/``, the same copy its row was read from."""
        with self._lock:
            found = self._loader.load(self._home / FOLDER, self._home)
            subscription: Subscription | None = found.subscriptions.get(project)
            if subscription is None:
                known: str = ", ".join(found.subscriptions) or "none"
                raise ProjectNotFoundError(f'no project is named "{project}". Projects: {known}')
            try:
                mirrored: Mirrored = self._mirror.get(subscription.repo, subscription.branch, max_age=self._refresh)
            except (GitHubError, OSError) as e:
                raise ProjectError(f"{subscription.repo} cannot be read: {e}") from None
            # A followed project's settings come from its files only, never from the server's environment.
            return self._rows.pipeline(mirrored.root, {}, name, found.bundles.bundles.get(subscription.bundle or ""))

    def _reads_anonymously(self, subscriptions: Iterable[Subscription]) -> bool:
        """True when the repositories would be read without a token. A refused App is not that: its row says why."""
        if self._token is None:
            return False
        try:
            return all(self._token(s.repo).value is None for s in subscriptions)
        except GitHubError:
            return False

    def _row(self, subscription: Subscription, bundle: Bundle | None) -> dict[str, Any]:
        followed: dict[str, Any] = _subscription_fields(subscription)
        try:
            mirrored: Mirrored = self._mirror.get(subscription.repo, subscription.branch, max_age=self._refresh)
        except (GitHubError, OSError) as e:
            return empty_row(subscription.name, subscription.name) | followed | {"error": str(e)}
        # A followed project's settings come from its files only, never from the server's environment.
        row: dict[str, Any] = self._rows.row(
            mirrored.root, {}, project_id=subscription.name, name=subscription.name, bundle=bundle
        )
        row |= followed | {"commit": mirrored.commit, "path": ""}
        # A repository with no factory/ folder is the normal start: it runs the built-in pipe, so nothing to warn about.
        row["notice"] = (
            f"Left out (links, submodules or over 1 MB): {', '.join(mirrored.skipped)}" if mirrored.skipped else None
        )
        return row


def _subscription_fields(subscription: Subscription) -> dict[str, Any]:
    return {
        "description": subscription.description,
        "repo": subscription.repo,
        "org": subscription.org,
        "url": subscription.url,
        "branch": subscription.branch,
        "tags": list(subscription.tags),
        "teams": list(subscription.teams),
        "team": subscription.team,
        "owners": list(subscription.owners),
        "subscription": subscription.file,
        "bundle": subscription.bundle,
    }


def github_tokens(
    env: Mapping[str, str], api_url: str, connection: Callable[[str], Token | None] | None = None
) -> Callable[[str], Token]:
    """The token to read a repository with: asked before each request to GitHub, as the API and the scheduler do.

    ``connection`` gives the ``github_default`` connection's token for a repository, or None when there
    is none. Asking each time means a connection added in the web is used at once, and an App can sign in as
    the installation that owns the repository. Without one, the token from the environment or ``gh``
    (looked up once) is used.
    """
    fallback: Token = find_token(env, api_url)

    def current(repo: str) -> Token:
        return (connection(repo) if connection else None) or fallback

    return current


def build_home_source(
    home: Path, env: Mapping[str, str], *, connection: Callable[[str], Token | None] | None = None
) -> HomeDashboardSource:
    """The home source as the API runs it: settings from ``platform.toml``, the token, the GitHub client."""
    settings: PlatformSettings = load_platform_settings(home, env)
    current: Callable[[str], Token] = github_tokens(env, settings.github.api_url, connection)
    client = HttpGitHubClient(settings.github.api_url, current)
    mirror = RepoMirror(client, home / CACHE, clock=time.monotonic)
    return HomeDashboardSource(home, mirror, refresh_seconds=settings.refresh.seconds, token=current)
