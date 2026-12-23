# 0008: A maintainer answers on the issue in free text

- Status: accepted, 2026-12-23
- Decides: how a job that waits for a maintainer is answered on its GitHub issue. Extends
  [0004](0004-issue-answers.md), which left those steps to the page.

## Context

A maintainer could answer on the issue with a command that names an outcome, such as `/approve`. That asks people to
learn the pipe's words, and to put the right one first. They want to write what they mean.

## Decision

1. **`/mfactory` and free text.** A reply that starts with `/mfactory` is for the platform; the rest is in the writer's
   own words and language. Any other reply is conversation, and is not read.
2. **Only someone who can push** to the repository is answered, checked before a model sees the text. (With sign-in
   on, [0015](0015-people-on-trackers.md) asks the platform's teams instead.)
3. **A model names the outcome, and does nothing else.** The default agent `read-reply`, which a home can extend, is given
   what the step asks, the outcomes it takes with where each leads, and the reply. It has no tools. The engine still
   refuses an outcome the step does not take. It is not given the spec or the issue: an outsider wrote part of those.
4. **When it cannot tell, it asks.** A question, a reply with two meanings, or a wish the step has no outcome for leaves
   the job where it is, with a comment that says what was not clear. An approval with a change in it is a request for
   changes.
5. **The platform says how it read a reply**, in a comment, since a model can be wrong. A reply that is only an outcome's
   name (`/mfactory approve`) needs no model and gets no comment.
6. **A reply is read once.** The platform's comment about it carries its id in a hidden marker, and only a marker in a
   comment by the platform's own account counts. A model that fails is asked again on the next tick.
7. **The scheduler runs it,** as it is what reads the issue. It gains LangGraph and looks for the model's key where the
   worker does. With no key, it says so on the issue, and the page still answers.

## Consequences

- An approval on the issue starts work on the strength of a model's reading. The agent is told to prefer asking, and the
  pull request still waits for a person.
- The tokens of a reading are in the scheduler's log, not in the job's cost.

## Alternatives

- **Keep the named commands.** Exact and free, and people have to learn them.
- **Read every reply without `/mfactory`.** A discussion between maintainers would move jobs.
- **Make it a job step for the worker.** Its cost and trace would be kept, and each reply would need a queue and a state
  of its own.
