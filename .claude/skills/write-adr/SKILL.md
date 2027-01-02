---
name: write-adr
description: Write or supersede a decision record in docs/adr for modular-factory-platform. Use when a change makes, changes or reverses a decision that others will have to live with (a new service, a stored format, a security rule, a public name, a dependency), or when the user asks for an ADR or a decision record.
---

# Write a decision record

A record says what was decided, why, and what it costs. An ordinary fix or a refactor needs none.

1. Find the next number. Count files that are not committed yet, and look at `master`, where another branch may have
   taken the number:

   ```bash
   git fetch origin
   { ls docs/adr; git ls-tree --name-only origin/master docs/adr/ | xargs -n1 basename; } | sort -u | tail -3
   ```

2. Read one or two records on the same subject, so that the new one does not contradict them without saying so.

3. Write `docs/adr/NNNN-short-name.md`:

   ```markdown
   # NNNN: The decision, as a sentence

   - Status: accepted, YYYY-MM-DD
   - Supersedes [0007](0007-bundles.md).

   ## Context

   What was true before, and what was wrong with it.

   ## Decision

   1. One numbered point for each thing decided, so that others can cite it.

   ## Consequences

   - What gets harder, what stays as it was, and what people have to do.
   ```

   Leave out the second line of the list when nothing is superseded. `- Builds on [...]` and
   `- Replaces decision 5 of [...]` are used too. Keep it under a page, in plain words. Put the costs under
   Consequences, not only the gains.

4. If it replaces a whole record, change that record's status to `superseded by [NNNN](NNNN-short-name.md), YYYY-MM-DD`.
   Leave the rest of the old text alone: it is history.

5. Add a line to the list in `docs/adr/README.md`. Mark a superseded record there as well.

6. Link to the record from the package README that describes the behaviour. Do not link from a record to a plan
   (`docs/*-plan.md`) that is not in git.
