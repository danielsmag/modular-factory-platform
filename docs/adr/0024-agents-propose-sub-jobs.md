# 0024: Agents propose sub jobs, a person opens them

- Status: accepted, 2026-12-28
- Extends [0022](0022-sub-jobs.md) and [0023](0023-agents-pick-sub-jobs.md).

## Context

An issue may need work from other teams, most often because the change touches a repository another team owns. 0023 lets
an agent pick from a list in the pipe, and that list has to be written and kept for every pipe. The platform already
knows most of it: a followed project names its repository and the team that owns it.

## Decision

1. The agent at a step that leads to a maintainer's approval may propose sub jobs. In the built-in pipe that is `spec`.
   Nothing about it is in the pipe. A step that picks for a `jobs` step (0023) is not asked to.
2. The worker tells it of every other followed project (repository, description, owner) and every team, with the line on
   what the team does, which who manages the team writes in Settings.
3. It ends its answer with a `sub-jobs` block of at most five. Each names a project, for a change in that repository, or
   a team. A block that is wrong, or names one that is not listed, is a failed run and is tried again.
4. **Nothing opens before a person approves.** This takes the place of the list in the pipe: an issue's text can sway
   what is proposed. The approver sees each one and may change it, give it to another team or leave it out. An approval
   on the issue opens all.
5. A sub job for a repository is a job of that project, assigned to the team that owns it. The parent may so be of
   another project, and its approver may open a job in a project they do not see, but only in one that was proposed.
6. It runs `one-answer`: a person of the team answers, and no agent runs. It is given what the approver approved.
7. The sub jobs are stored with the move, and the parent waits for them before its next step, as in 0022.
8. Who may answer such a sub job, and sees its project, may let agents do it instead: it starts over on a pipe of its
   project, and the parent goes on waiting. That spends tokens and changes the repository, so it is the owner's choice.
9. The text of a sub job is given to agents inside a fence: an agent may have written it.

## Consequences

- Who reads the spec of a job may read the names of projects they do not see. The comment on the issue says only how
  many sub jobs there are, and leaves the block out; the agent is told to name no project or team elsewhere, which
  nothing enforces.
- The agent reads its own repository only. What is in the other one it knows from the list, the request and its own code.
- With sign-in off there are no teams, and nothing is proposed.
- When a team rejects its sub job the parent stays paused until someone says to go on.

## Alternatives

- **Open them as soon as they are proposed.** Anyone who can write an issue could then send work to any team.
- **Let the agent name the owner.** The platform knows it, and the agent could be wrong.
