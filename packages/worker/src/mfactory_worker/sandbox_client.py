"""The worker's side of the sandbox's HTTP API (``packages/sandbox``): workspaces, files, and commands.

The sandbox holds no secret, so this is the only thing the worker gives it: the bearer token, which is the sandbox's
own. Every method raises ``SandboxError`` with the sandbox's reason when it refuses or cannot be reached.
"""

import json
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, BinaryIO, Final

from mfactory_core.errors import FactoryError

UPLOAD_TIMEOUT_SECONDS: Final = 600.0
CALL_TIMEOUT_SECONDS: Final = 60.0
RUN_SLACK_SECONDS: Final = 30.0
"""How long past a command's own timeout the worker waits for the sandbox to answer."""


class SandboxError(FactoryError):
    """The sandbox refused a request, or could not be reached. The message says why."""

    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


@dataclass(frozen=True, slots=True)
class FileEntry:
    path: str
    mode: str
    """``100644``, ``100755``, or ``120000`` for a symlink."""
    sha: str
    """The git blob id of its content."""


@dataclass(frozen=True, slots=True)
class CommandResult:
    exit_code: int | None
    """None when the command ran out of time and was killed."""
    timed_out: bool
    output: str
    """The end of the command's output and error."""
    truncated: bool
    """The command wrote more than ``output`` holds: its start was dropped."""


class SandboxClient:
    def __init__(
        self, url: str, token: str, *, command_timeout_seconds: float = 600.0, output_kb: int = 64
    ) -> None:
        self._url = url.rstrip("/")
        self._token = token
        self._command_timeout = command_timeout_seconds
        self._output_kb = output_kb

    def put_workspace(self, workspace: str, archive: BinaryIO, hours: float) -> None:
        """Make ``workspace`` from a ``.tar.gz`` of a repository, replacing one of that name."""
        archive.seek(0, 2)
        size: int = archive.tell()
        archive.seek(0)
        self._call(
            "PUT",
            f"/workspaces/{_name(workspace)}?{urllib.parse.urlencode({'hours': hours})}",
            data=archive,
            headers={"Content-Type": "application/gzip", "Content-Length": str(size)},
            timeout=UPLOAD_TIMEOUT_SECONDS,
        )

    def delete_workspace(self, workspace: str) -> None:
        self._call("DELETE", f"/workspaces/{_name(workspace)}")

    def tree(self, workspace: str, *, base: bool = False) -> list[FileEntry]:
        """The workspace's files, or with ``base``, as they were when it was made."""
        found: Any = json.loads(self._call("GET", f"/workspaces/{_name(workspace)}/tree{'?base=1' if base else ''}"))
        return [FileEntry(e["path"], e["mode"], e["sha"]) for e in found["entries"]]

    def read(self, workspace: str, path: str) -> bytes:
        return self._call("GET", f"/workspaces/{_name(workspace)}/files?{urllib.parse.urlencode({'path': path})}")

    def write(self, workspace: str, path: str, data: bytes) -> None:
        self._call(
            "PUT",
            f"/workspaces/{_name(workspace)}/files?{urllib.parse.urlencode({'path': path})}",
            data=data,
            headers={"Content-Type": "application/octet-stream"},
        )

    def delete_file(self, workspace: str, path: str) -> None:
        self._call("DELETE", f"/workspaces/{_name(workspace)}/files?{urllib.parse.urlencode({'path': path})}")

    def run(
        self,
        workspace: str,
        command: str | Sequence[str],
        *,
        timeout_seconds: float | None = None,
        output_kb: int | None = None,
    ) -> CommandResult:
        """Run a shell line (a string) or a program with its arguments (a list) in the workspace."""
        timeout: float = timeout_seconds or self._command_timeout
        asked: dict[str, Any] = {"timeout": timeout, "output_kb": output_kb or self._output_kb}
        asked["shell" if isinstance(command, str) else "argv"] = command if isinstance(command, str) else list(command)
        answer: Any = json.loads(
            self._call(
                "POST",
                f"/workspaces/{_name(workspace)}/run",
                data=json.dumps(asked).encode(),
                headers={"Content-Type": "application/json"},
                timeout=timeout + RUN_SLACK_SECONDS,
            )
        )
        return CommandResult(answer["exit_code"], answer["timed_out"], answer["output"], answer["truncated"])

    def _call(
        self,
        method: str,
        path: str,
        *,
        data: bytes | BinaryIO | None = None,
        headers: dict[str, str] | None = None,
        timeout: float = CALL_TIMEOUT_SECONDS,
    ) -> bytes:
        request = urllib.request.Request(  # noqa: S310 - the configured sandbox URL
            self._url + path,
            data=data,
            headers={"Authorization": f"Bearer {self._token}", **(headers or {})},
            method=method,
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310
                return response.read()
        except urllib.error.HTTPError as e:
            raise SandboxError(_reason(e), e.code) from None
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            raise SandboxError(f"could not reach the sandbox at {self._url}: {getattr(e, 'reason', e)}") from None


def _name(workspace: str) -> str:
    return urllib.parse.quote(workspace, safe="")


def _reason(error: urllib.error.HTTPError) -> str:
    try:
        said: str = str(json.loads(error.read()).get("error") or "")
    except (ValueError, AttributeError, OSError):
        said = ""
    if error.code == 401:
        return "the sandbox refused the token: MFACTORY_SANDBOX_TOKEN differs between the worker and the sandbox"
    return f"the sandbox answered {error.code}: {said or error.reason}"
