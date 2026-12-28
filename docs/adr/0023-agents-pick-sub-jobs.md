# 0023: An agent picks sub jobs from a list

- Status: accepted, 2026-12-27
- Extends [0022](0022-sub-jobs.md).

## Context

A `jobs` step opens the same sub jobs for every issue. Which teams an issue needs differs, and a person has to add the
others by hand. 0022 did not let agents open sub jobs, because an issue's text is untrusted and jobs spend tokens.

## Decision

1. A `jobs` step may name an agent step of its pipe under `choose`. That agent picks which entries of `open` are opened.
2. It only picks. Titles, teams, pipes and files stay in the pipe, so an issue's text can sway the pick, not extend it.
3. Each entry says `when` it is needed, for the agent, or `always: true`: opened whatever the agent picks.
4. The agent is given the list with its input, and answers with a line such as `OPEN: devops, legal` or `OPEN: none`.
   A run without that line, or with a name that is not listed, failed: it is tried again, then escalated.
5. Without a pick that can be read, every entry is opened. That is when the agent's step was switched off, or a person
   ended it without an `OPEN:` line.
6. When nothing is picked and no entry is `always`, the step ends with `PASS` at once. The history names the entries
   that were not opened.
7. A default agent `pick-teams` ships with the platform. No default pipe uses it.

## Consequences

- An issue's text can still talk the agent out of a review. An entry that must not be missed needs `always: true`.
- A person ending the agent's step may write the `OPEN:` line themself.
- One agent step picks for one `jobs` step.

## Alternatives

- **Let the agent name any team.** An issue could then send work to, or show itself to, a team nobody listed.
- **Run the agent inside the `jobs` step.** A separate step has its own trace, retries and file, and a person's step can
  go between the two.
