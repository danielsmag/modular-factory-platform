# 0030. A step can be done by a remote agent, over A2A

Status: accepted, 2026-12-30.

## Context

A security team has its own agent, on its own model, behind its own address. An agent outside the platform could end a
step only by calling `report_outcome` itself, after looking for work. The platform could not ask one.

## Decision

- A remote agent is an agent: a folder in the home's `agents/`, deployed as any other, with `a2a: <connection id>` in
  its `agent.yaml`. The step is `type: agent`, as for any agent, and the pipe does not say who does it.
- Where the agent lives and its token are an `a2a` connection. The protocol is A2A 1.0, over JSON-RPC or HTTP+JSON, and
  0.3 for an older agent. The client is `a2a-sdk`, behind `A2AClient`.
- **The worker does not wait inside a call.** It sends the work, keeps the id of the agent's task on the run, and gives
  the job back. Each later claim asks about the task once, after 5 seconds at first and 60 at most.
- **A step done by a remote agent must have `reads`**: that is what is sent, and nothing else of the job but its key,
  its project, its repository, its branch and its pull request.
- The policies are asked once, before the work is sent, about a tool that writes named `a2a__<connection id>`.
- The token goes only to the origin the connection names. A card whose interface is elsewhere is refused, and no
  redirect is followed.
- The answer is text from outside: it needs an outcome of the step, and a public repository's job keeps its agents' text
  off GitHub, as in [ADR 0025](0025-agents-use-other-systems.md).
- A task that asks for an answer or a sign-in is cancelled, and the run fails: a step has no one to ask.
- A task whose job has left the step is cancelled by an idle worker, and its run ends as `dropped`.

## Consequences

- A remote agent that thinks for an hour holds no worker. A network error, or a worker that died, asks about the same
  task again. Only a worker that dies between the agent's answer to the send and the save of the task's id sends twice.
- The platform sees one call out and one answer back: no tools, no tokens, no cost. The run's model is
  `a2a:<name> <version>`, from the agent's card, so a change on the other side shows in the runs.
- A remote agent cannot be evaluated with `mfactory-cli eval`, and cannot take the name of a default agent.
- It gets no workspace: it fetches the code with its own credentials.

## Alternatives

- **A second `AgentRunner`.** One call that returns the answer would hold a worker for as long as the agent thinks, and
  would send the work again after a crash.
- **A step type of its own.** Who does a step would then be the project's choice. Agents are the home's.
- **A local agent that calls the remote one as a tool.** It spends a model to pass text on, and its model would say the
  outcome.
