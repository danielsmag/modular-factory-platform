# 0011: A reply on the Jira ticket answers the job

- Status: accepted, 2026-12-23
- Decides: how a job from a Jira ticket is answered on it. Extends [0004](0004-issue-answers.md) and
  [0008](0008-free-text-replies.md) to Jira; changes point 6 of [0010](0010-jira-comments.md).

## Decision

1. **The reporter answers an `author` step.** Their first comment after the question is the answer, as the issue author's
   is on GitHub. Anyone else's is not, the assignee's included. A ticket whose reporter Jira hides is answered on the page.
2. **Anyone who can comment answers a maintainer's step**, with `/mfactory` and free text. Jira cannot tell the platform
   who may push to the repository, and the people who may comment on a ticket are the team's own choice in Jira.
3. **"After the question" is by place** in the ticket's comments, ordered by when they were written: Jira does not promise
   that ids grow. This holds for GitHub too, where the ids say the same.
4. **A done ticket rejects.** While a job waits at an `author` step that takes `REJECT`, a ticket in any status of Jira's
   Done category rejects it, whoever moved it. The ticket itself is asked, since it may only have left the label, the
   sprint or the statuses its project follows.
5. **Who answered** is kept as `jira:<account id>`, with the name Jira shows, and what they wrote reaches an agent inside
   a fence, as data.

## Consequences

- Anyone who can comment on a followed ticket can approve a spec, and so start a build, or end the job. Their text also
  reaches the `read-reply` model. Who may comment is set in the Jira project's permissions. Merging still takes a person
  on GitHub in the default pipe.
- In a Jira Service Management project that includes customers. Do not follow one.
- When the platform's question was deleted, the comments after it are told by their ids, and the platform's earlier
  answers by their marker alone.

## Alternatives

- **A list of account ids in the project.** Strict, but the ids are unreadable and the list goes stale.
- **Only the Jira project's administrators.** The platform's account would have to be one to ask.
