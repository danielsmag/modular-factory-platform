# Decision records

One file per decision, numbered in the order they were made. Each says what was decided, why, and what
it costs.

- [0001-jobs-engine.md](0001-jobs-engine.md): jobs run on a small engine in core, kept in PostgreSQL;
  a worker service runs deployed agents (D9, D7, D4)
- [0002-issue-jobs.md](0002-issue-jobs.md): a scheduler service turns labelled GitHub issues into jobs,
  numbered within their project
- [0003-issue-comments.md](0003-issue-comments.md): the platform comments on a job's issue through an
  outbox when the job needs a person and when it ends
- [0004-issue-answers.md](0004-issue-answers.md): the author's reply on the issue answers a job that waits for
  them; closing the issue rejects it
- [0005-executors.md](0005-executors.md): `build`, checks, `merge` and `verify` run on their own; the repository's
  code runs in a sandbox service that holds no secret (B1, D7)
- [0006-tracing.md](0006-tracing.md): a run's trace is kept in PostgreSQL, redacted, with LangSmith off; an optional
  OTLP export, metadata only unless asked, goes to any tracing backend
- [0007-bundles.md](0007-bundles.md): a bundle is one folder in the home that binds projects, pipes and
  connections (superseded by 0018)
- [0008-free-text-replies.md](0008-free-text-replies.md): a maintainer answers on the issue with `/mfactory` and free
  text, and a model says which outcome it means
- [0009-jira-jobs.md](0009-jira-jobs.md): a project's labelled Jira tickets become jobs, as its GitHub issues do
- [0010-jira-comments.md](0010-jira-comments.md): a job writes its comments and its status label on its Jira ticket
- [0011-jira-answers.md](0011-jira-answers.md): the reporter's reply on the ticket answers the job, and anyone who can
  comment answers a maintainer's step with `/mfactory`
- [0012-jira-moves.md](0012-jira-moves.md): the ticket moves on its board as its job goes, and a merged pull request ends
  the job
- [0013-jira-any-project.md](0013-jira-any-project.md): a labelled ticket of any Jira project becomes a job, and says or
  is asked which project it is for
- [0014-people-and-roles.md](0014-people-and-roles.md): the platform has its own users, who sign in with a
  password; the first is made by `mfactory-init`
- [0015-people-on-trackers.md](0015-people-on-trackers.md): with sign-in on, a `/mfactory` reply is taken from the
  project's team
- [0016-issue-authors.md](0016-issue-authors.md): whose issues become jobs, and who a question mentions
- [0017-api-tokens.md](0017-api-tokens.md): scripts and MCP clients sign in with a user's API token
- [0018-no-bundles.md](0018-no-bundles.md): bundles are gone; a project names its own connections
- [0019-job-desks.md](0019-job-desks.md): a job desk is some projects shared with users and teams, who see and answer
  their jobs
- [0020-job-assignees.md](0020-job-assignees.md): a job is assigned to one user, who finds it across every desk
- [0021-jobs-wait.md](0021-jobs-wait.md): a job may be assigned to a team, and may wait for a user or a team, paused;
  who holds it sees that one job
- [0022-sub-jobs.md](0022-sub-jobs.md): a job, or a `jobs` step of its pipe, opens sub jobs for other teams, waits for
  all of them, and gets what they wrote
- [0023-agents-pick-sub-jobs.md](0023-agents-pick-sub-jobs.md): an agent picks which of a `jobs` step's sub jobs are
  opened, from the list in the pipe
- [0024-agents-propose-sub-jobs.md](0024-agents-propose-sub-jobs.md): an agent proposes sub jobs for other repositories
  and teams, with nothing in the pipe; they open when a person approves, and the owner may let agents do theirs
- [0025-agents-use-other-systems.md](0025-agents-use-other-systems.md): agents reach other systems over MCP, and a
  public repository's issue does not show what they read
- [0026-agents-use-github-and-jira.md](0026-agents-use-github-and-jira.md): agents use GitHub and Jira through the
  existing connections; a GitHub App gives them a token that only reads the job's repository
- [0027-policies.md](0027-policies.md): the home's `policies/` permit and forbid agents' tool calls, by agent, team, pipe
  or project
- [0028-step-reads.md](0028-step-reads.md): a pipe's agent step may list what its agent is given
- [0029-job-keys.md](0029-job-keys.md): a job is named `MF-<id>` everywhere, one key across the platform
- [0030-remote-agents.md](0030-remote-agents.md): a step can be done by a remote agent, over A2A
- [0031-skills-kit.md](0031-skills-kit.md): `mfactory-cli skills install` gives a coding tool skills for the platform
- [0032-ask-a-jobs-agent.md](0032-ask-a-jobs-agent.md): a job's agent can be asked about its run; a worker starts it
  again, without tools, to answer
- [0033-agentcore-agents.md](0033-agentcore-agents.md): a remote agent can be on Amazon Bedrock AgentCore, signed in to
  with AWS credentials, with a session for each run
- [0034-sandbox-egress.md](0034-sandbox-egress.md): the sandbox reaches only the package registries and the hosts a home
  adds, through a proxy
- [0035-people-stop-jobs.md](0035-people-stop-jobs.md): a person can stop a job at any step, and every change a person
  makes to a job is logged
- [0036-the-planner.md](0036-the-planner.md): an agent that answers people's questions about the platform, reads only,
  and sees what the person who asks may see
- [0037-the-planner-changes-jobs.md](0037-the-planner-changes-jobs.md): in the chat the planner changes jobs as the person
  who asks, at most 5 a message, and each change is logged
- [0038-the-planner-compares-open-jobs.md](0038-the-planner-compares-open-jobs.md): the planner looks for duplicates and
  dependencies among the open jobs, and a person decides about each
- [0039-scheduled-questions-to-the-planner.md](0039-scheduled-questions-to-the-planner.md): people have the planner answer
  a question each hour, day or week, and it only reads for that
- [0040-ask-the-planner-over-mcp.md](0040-ask-the-planner-over-mcp.md): a coding tool may ask the planner, which only
  reads there, in conversations apart from the page's chat
- [0041-policies-enforce-in-a-new-home.md](0041-policies-enforce-in-a-new-home.md): a new home enforces its policies, and one
  policy can be tried with `mode: log` in its file
- [0042-desks-show-their-teams-jobs.md](0042-desks-show-their-teams-jobs.md): a desk also shows the jobs of other projects
  that are with one of its teams, to who is in that team
- [0043-job-priority.md](0043-job-priority.md): a job is urgent, high, normal or low; workers take the most urgent first,
  and a sub job starts with its parent's
- [0044-https-for-other-machines.md](0044-https-for-other-machines.md): a home opens the page to other machines with a name
  and a Caddy service in the compose file, and the session cookie is `Secure` over https
- [0045-monthly-budgets.md](0045-monthly-budgets.md): a project and the organization may have a monthly budget in dollars;
  once it is reached no agent starts, and admins are warned before
- [0046-job-effort.md](0046-job-effort.md): a job says how hard its agents think, a sub job starts with its parent's, and
  only a model known to take an effort is sent one
- [0047-audit-log.md](0047-audit-log.md): who changed users, teams, desks, tokens and connections is logged, without
  secrets, for the organization's admin
- [0048-api-tokens-expire.md](0048-api-tokens-expire.md): a new API token works for a year at most, 90 days by default; those
  from before keep working
- [0049-checks-run-on-their-own.md](0049-checks-run-on-their-own.md): a worker ends the `checks` step, by the
  repository's CI and the step's commands, and asks a person when nothing can tell
