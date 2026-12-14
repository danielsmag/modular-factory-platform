"""A job's workspace: a repository at one commit, in the sandbox, and the way back to GitHub as a commit.

``open`` downloads the commit's tarball from GitHub and uploads it to the sandbox, where the agent reads and changes
the files and runs commands. ``commit`` finds what changed in the sandbox and makes it a commit through GitHub's
Git Data API: no checkout and no git here, so nothing in the repository runs in the worker. A workspace commits once.
"""

import tempfile
from dataclasses import dataclass
from typing import Final, Literal

from mfactory_core.errors import FactoryError
from mfactory_core.github import GitHubContents, NewTreeEntry
from mfactory_worker.sandbox_client import CommandResult, FileEntry, SandboxClient

WORKSPACE_HOURS: Final = 24.0

type Kind = Literal["added", "changed", "deleted"]


class WorkspaceError(FactoryError):
    """The workspace cannot do what was asked of it."""


@dataclass(frozen=True, slots=True)
class Change:
    path: str
    kind: Kind
    mode: str
    """The file's git mode now; for a deleted file, the one it had."""
    sha: str | None
    """The git blob id of its content now, or None when it is deleted."""


class Workspace:
    """Made by ``open``. Takes the sandbox and GitHub, so a test passes real ones over a local port."""

    def __init__(
        self, sandbox: SandboxClient, github: GitHubContents, workspace_id: str, repo: str, commit: str, tree: str
    ) -> None:
        self._sandbox = sandbox
        self._github = github
        self._id = workspace_id
        self._repo = repo
        self._commit = commit
        self._tree = tree
        self._committed = False

    @classmethod
    def open(
        cls,
        sandbox: SandboxClient,
        github: GitHubContents,
        repo: str,
        ref: str | None,
        workspace_id: str,
        *,
        hours: float = WORKSPACE_HOURS,
    ) -> Workspace:
        """Make workspace ``workspace_id`` from ``ref`` of ``repo``: a branch or a commit, else the default branch."""
        commit: str = github.head(repo, ref)
        tree: str = github.commit_tree(repo, commit)
        with tempfile.TemporaryFile() as archive:  # on disk: a repository can be larger than memory should hold
            github.tarball(repo, commit, archive)
            sandbox.put_workspace(workspace_id, archive, hours)
        return cls(sandbox, github, workspace_id, repo, commit, tree)

    @property
    def id(self) -> str:
        return self._id

    @property
    def commit_id(self) -> str:
        """The commit the workspace was made from."""
        return self._commit

    def read(self, path: str) -> bytes:
        return self._sandbox.read(self._id, path)

    def write(self, path: str, data: bytes) -> None:
        self._sandbox.write(self._id, path, data)

    def run(self, command: str | list[str]) -> CommandResult:
        return self._sandbox.run(self._id, command)

    def tree(self) -> list[FileEntry]:
        return self._sandbox.tree(self._id)

    def changes(self) -> list[Change]:
        """What differs from the files as they were uploaded, by path.

        The comparison is with the upload, not with GitHub's tree: a tarball leaves out files a repository marks
        ``export-ignore`` and rewrites ``export-subst`` ones, and neither is the agent's doing.
        """
        before: dict[str, FileEntry] = {e.path: e for e in self._sandbox.tree(self._id, base=True)}
        after: dict[str, FileEntry] = {e.path: e for e in self._sandbox.tree(self._id)}
        found: list[Change] = []
        for path in sorted(before.keys() | after.keys()):
            old, new = before.get(path), after.get(path)
            if new is None and old is not None:
                found.append(Change(path, "deleted", old.mode, None))
            elif old is None and new is not None:
                found.append(Change(path, "added", new.mode, new.sha))
            elif old is not None and new is not None and (old.sha, old.mode) != (new.sha, new.mode):
                found.append(Change(path, "changed", new.mode, new.sha))
        return found

    def commit(self, branch: str, message: str) -> str:
        """Commit the changes on top of the commit this was opened from, and put ``branch`` there. Returns the commit.

        ``branch`` is made when it does not exist. When it does, it is moved only forward: a branch someone else has
        pushed to since this was opened is refused (GitHubError, 422), not overwritten.
        """
        if self._committed:
            raise WorkspaceError("this workspace has made its commit already: open a new one")
        changes: list[Change] = self.changes()
        if not changes:
            raise WorkspaceError("nothing changed")
        entries: list[NewTreeEntry] = []
        for change in changes:
            blob: str | None = None
            if change.kind != "deleted":
                blob = self._github.create_blob(self._repo, self._sandbox.read(self._id, change.path))
            entries.append(NewTreeEntry(change.path, change.mode, blob))
        tree: str = self._github.create_tree(self._repo, self._tree, entries)
        commit: str = self._github.create_commit(self._repo, message, tree, [self._commit])
        if self._github.ref(self._repo, branch) is None:
            self._github.create_ref(self._repo, branch, commit)
        else:
            self._github.update_ref(self._repo, branch, commit)
        self._committed = True
        return commit

    def close(self) -> None:
        """Remove the workspace from the sandbox."""
        self._sandbox.delete_workspace(self._id)
