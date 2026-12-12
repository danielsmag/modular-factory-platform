"""What an agent is given at a step: the request, then what the earlier steps wrote.

The worker passes this text to the agent. A person or a tool that does a step by hand reads the same text.
"""

from collections.abc import Iterable

from mfactory_core.jobs.model import Job, JobFile


def latest_files(files: Iterable[JobFile]) -> list[JobFile]:
    """The newest file of each name, oldest first: a step that ran twice shows only its last text."""
    newest: dict[str, JobFile] = {}
    for file in sorted(files, key=lambda f: f.at):
        newest.pop(file.name, None)
        newest[file.name] = file
    return list(newest.values())


def input_text(job: Job, files: Iterable[JobFile]) -> str:
    """The job's title and text as Markdown, then each earlier step's newest file under its name."""
    parts: list[str] = [f"# {job.title}", job.text.strip() or "(no text)"]
    earlier: list[JobFile] = latest_files(files)
    if earlier:
        parts.append("## What the earlier steps wrote")
        parts += [f"### {file.name}\n\n{file.body.strip()}" for file in earlier]
    return "\n\n".join(parts) + "\n"
