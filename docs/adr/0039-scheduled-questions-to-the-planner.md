# 0039: People have the planner answer a question on a schedule, and it only reads for that

- Status: accepted, 2027-01-02
- Extends [0036](0036-the-planner.md) and [0037](0037-the-planner-changes-jobs.md).

## Context

People ask the planner the same thing every morning: what failed, what waits for them. They want to find the answer
when they come in. Nobody is at the keyboard at that time, to ask for a change or to notice a wrong one.

## Decision

1. A scheduled task is a question to the planner, and nothing else: it starts no job and runs no pipe. It is asked each
   hour, day or week, at a time in its owner's time zone. There is no cron text.
2. The scheduler, of which one copy works, only adds the question as a message with `source = task`. A worker answers it
   on a thread of its own.
3. It is answered as its owner, with the rights they have at that moment, and only with the tools that read. Of all
   sources only the chat gets a tool that changes anything.
4. Questions are kept in `mfactory_planner_tasks`. They are their owner's alone, as conversations are, also for an
   admin. With sign-in off everyone shares them.
5. A time that passed while the scheduler was down is asked once. A question whose last message has no answer yet is not
   asked again. When its owner is switched off, it is paused.
6. The answer is an alert on the owner's home page until they have read it, and stays on the Planner page.
7. A question is scheduled and changed by text, in the chat: "every morning at 9, tell me which of my jobs failed". There
   is no form and no route for it. The Planner page lists them, and can pause or delete one. What the planner does to
   them counts as a change: it is among the 5 of a message, and a policy that forbids its `writing` tools forbids it.

## Consequences

- Each answer spends model tokens with nobody asking at that moment. `[planner] max_tasks` (20) is the most one user may
  have, the shortest interval is an hour, and 0 turns them off.
- Questions due at the same time are answered one after the other by each worker, so some come later than their time.
- The model turns the words into a time, and can get it wrong. It has to say back what it scheduled, and the panel shows
  the time it used.
- Making, changing and deleting one is in the log of the process that did it, and in the chat's message when the planner
  did. It is not in a job's log, since it is about no job.
- The answers of a deleted question stay in the database, and are not shown any more.
- On the day the clocks change a question is asked at its local time. One at a time that the day skips is asked an hour
  later by the clock.
