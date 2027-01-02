# 0033. A remote agent can be on Amazon Bedrock AgentCore

Status: accepted, 2027-01-02.

## Context

A user has an agent on AgentCore Runtime. AgentCore can host A2A agents, but an `a2a` connection ([ADR
0030](0030-remote-agents.md)) cannot call one that uses AWS sign-in: it signs each request, where the connection sends one
fixed token. AgentCore also gives each session its own machine, so a task has to be asked about in the session it was
sent in.

## Decision

- A connection type of its own, `agentcore`: the runtime's ARN, its endpoint, and an AWS access key, or none to use the
  platform's own credentials. An agent names it with `a2a: <connection id>`, as it names an `a2a` one.
- Calls go to the address made from the ARN. The card's own address is not used: it is often the container's local one.
- **One session for each run**, in every call about it. Its id is made from the run's id and start time, so any worker
  can make it again and the database keeps nothing new. A retry is a new run, on a new machine.
- A call that is no run's, such as reading the card for a page, uses one fixed session per runtime and caller, so an open
  page does not start machine after machine.
- A 409 or a 429 is sent again after 1, 2 and 4 seconds: AgentCore answers so before the agent has the request.

## Consequences

- The agent must return its task at once and work in the background: a call is cut after 60 seconds.
- A session is not stopped when its run ends. It idles until the runtime's own timeout.
- Whoever edits connections can call any runtime the platform's AWS credentials may call. The operator limits those.
- A runtime takes AWS sign-in or JWTs, never both. One that takes JWTs is not supported yet.

## Alternatives

- **More fields on the `a2a` type.** Most would not apply to most agents, and the ARN already says the address.
- **The session kept in the database.** A migration, and a worker that died before saving it would lose the task.
