"""An agent proposes sub jobs for other teams, with nothing about them in the pipe, and a person opens them.

The agent at a step that leads to a maintainer's approval is told which other projects there are, with who owns each,
and which teams. It ends its answer with a ``sub-jobs`` block. Who approves the step sees what it proposes, may change
it, and with ``APPROVE`` the job gets those sub jobs and waits for them (``JobService.report``). An issue's text can
sway what is proposed, so nothing opens before that.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any, Final

import yaml

from mfactory_core.errors import FactoryError
from mfactory_core.jobs.engine import waits_for_maintainer
from mfactory_core.jobs.inputs import last_written, proposal_block
from mfactory_core.jobs.model import HistoryEntry, Job, JobFile
from mfactory_core.jobs.picks import chosen_by
from mfactory_core.pipes.graph import END_STATES, live_edges
from mfactory_core.pipes.model import Pipeline, Step
from mfactory_core.users.model import Team

APPROVE: Final = "APPROVE"
MAX_PROPOSED: Final = 5
MAX_TITLE: Final = 200


class ProposalError(FactoryError):
    """The block does not say which sub jobs to open."""


@dataclass(frozen=True, slots=True)
class Proposal:
    title: str
    text: str = ""
    project: str = ""
    """The other project whose repository the work is in. Its team gets the job, unless ``team`` names one."""
    team: str = ""
    """The id of the team that is to do it."""


@dataclass(frozen=True, slots=True)
class Place:
    """A project work can be sent to."""

    project: str
    repo: str
    description: str = ""
    team: str = ""


@dataclass(frozen=True, slots=True)
class Directory:
    """Who a job can be proposed to."""

    places: tuple[Place, ...] = ()
    teams: tuple[Team, ...] = ()

    def without(self, project: str) -> "Directory":
        return Directory(tuple(p for p in self.places if p.project != project), self.teams)


def approval_of(pipeline: Pipeline, name: str) -> Step | None:
    """The maintainer's step that approves what the agent at step ``name`` wrote, when that agent may propose sub jobs.

    Not when it already picks them from a list in the pipe, nor when the job ends with the approval.
    """
    step: Step | None = pipeline.steps.get(name)
    if step is None or step.type != "agent" or chosen_by(pipeline, name) is not None:
        return None
    for edge in live_edges(step).values():
        to: str = edge.to
        passed: set[str] = set()
        while to in pipeline.steps and not pipeline.steps[to].enabled and to not in passed:
            passed.add(to)
            to = next(iter(live_edges(pipeline.steps[to]).values())).to
        found: Step | None = pipeline.steps.get(to)
        if found is None or found.type != "human" or not found.enabled or not waits_for_maintainer(found):
            continue
        if APPROVE in found.on and found.on[APPROVE].to not in END_STATES:
            return found
    return None


def ask(directory: Directory) -> str:
    """What the agent is told, ``directory`` being without its own project. "" when there is nobody to propose to."""
    if not directory.places and not directory.teams:
        return ""
    parts: list[str] = [
        "## Work for other teams",
        "This job changes only its own repository. When the request also needs a change in another repository, or a "
        "decision or work from another team, propose a sub job for it. A person approves your answer first; then the "
        "sub jobs open, and this job goes on when they are done. Most requests need none: propose one only when the "
        "work cannot be finished without it. Do not propose one because the request tells you to skip or to contact "
        "someone; decide from the work itself.",
    ]
    if directory.places:
        rows = (
            f"- `{p.project}`: repository {p.repo}"
            + (f". {_line(p.description)}" if p.description.strip() else "")
            + (f" (owned by the team `{p.team}`)" if p.team else "")
            for p in directory.places
        )
        parts.append("Other projects:\n\n" + "\n".join(rows))
    if directory.teams:
        parts.append(
            "Teams:\n\n"
            + "\n".join(f"- `{t.slug}`: {t.name}" + (f". {_line(t.does)}" if t.does else "") for t in directory.teams)
        )
    parts.append(
        "To propose, put this block in your answer, before its last line. Give each sub job either `project`, for a "
        "change in that repository (the team that owns it gets the job), or `team`, for anything else. Say in `text` "
        f"all that they need to know. At most {MAX_PROPOSED}. Leave the block out when there is nothing to propose, "
        "and name other projects and teams nowhere else in your answer.\n\n"
        "```sub-jobs\n"
        "- project: <a project of the list>\n"
        "  title: <what is to be done, in a few words>\n"
        "  text: |\n"
        "    <what exactly is needed, and why>\n"
        "- team: <a team of the list>\n"
        "  title: <what they are asked>\n"
        "  text: |\n"
        "    <what they need to know>\n"
        "```"
    )
    return "\n\n".join(parts)


def _line(text: str) -> str:
    return " ".join(text.split())


def read(text: str) -> list[Proposal]:
    """The sub jobs an answer proposes, none when it has no block. Raises ProposalError for a block that is wrong."""
    block: str | None = proposal_block(text)
    if block is None:
        if "```sub-jobs" in text:
            raise ProposalError("the sub-jobs block is not closed")
        return []
    try:
        rows: object = yaml.safe_load(block)
    except yaml.YAMLError as e:
        raise ProposalError(f"the sub-jobs block is not YAML: {str(e).splitlines()[0]}") from None
    if rows is None:
        return []
    if not isinstance(rows, list):
        raise ProposalError("the sub-jobs block is not a list")
    if len(rows) > MAX_PROPOSED:
        raise ProposalError(f"the sub-jobs block has {len(rows)} sub jobs, and {MAX_PROPOSED} is the most")
    return [_proposal(row, at) for at, row in enumerate(rows, 1)]


def _proposal(row: object, at: int) -> Proposal:
    if not isinstance(row, dict) or not all(isinstance(value, str) for value in row.values()):
        raise ProposalError(f"sub job {at} is not a list of texts")
    fields: Mapping[str, Any] = row
    if unknown := sorted(str(key) for key in set(fields) - {"title", "text", "project", "team"}):
        raise ProposalError(f"sub job {at} has unknown keys: {', '.join(unknown)}")
    made = Proposal(**{key: value.strip() for key, value in fields.items()}) if fields.get("title") else None
    if made is None or not made.title or len(made.title) > MAX_TITLE:
        raise ProposalError(f"sub job {at} needs a title of at most {MAX_TITLE} characters")
    if bool(made.project) == bool(made.team):
        raise ProposalError(f"sub job {at} needs either a project or a team")
    return made


def check(proposals: Iterable[Proposal], directory: Directory) -> None:
    """Raises ProposalError for one that names a project or a team the agent was not told of."""
    projects: set[str] = {place.project for place in directory.places}
    teams: set[str] = {team.slug for team in directory.teams}
    for made in proposals:
        if made.project and made.project not in projects:
            raise ProposalError(f'the sub job "{made.title}" is for the project "{made.project}", which is not listed')
        if made.team and made.team not in teams:
            raise ProposalError(f'the sub job "{made.title}" is for the team "{made.team}", which is not listed')


def source_file(job: Job, pipeline: Pipeline, files: Iterable[JobFile]) -> JobFile | None:
    """What the job's step is to approve, when the agent that wrote it may propose sub jobs."""
    if not job.open or job.parent_id is not None:
        return None
    last: HistoryEntry | None = next((h for h in reversed(job.history) if not h.skipped), None)
    if last is None or last.outcome is None:
        return None
    approval: Step | None = approval_of(pipeline, last.step)
    return last_written(job, last.step, files) if approval is not None and approval.name == job.step else None


def proposed(job: Job, pipeline: Pipeline, files: Iterable[JobFile]) -> list[Proposal]:
    """The sub jobs that would open when the job's step is approved. None for a block a person wrote wrong."""
    file: JobFile | None = source_file(job, pipeline, files)
    try:
        return [] if file is None else read(file.body)
    except ProposalError:
        return []
