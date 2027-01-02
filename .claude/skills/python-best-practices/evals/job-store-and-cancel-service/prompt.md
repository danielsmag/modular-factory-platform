---
tags: [python-best-practices]
max_turns: 20
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Skill, Write, Edit, Bash]
---

write the store layer for jobs in python: a job has id, status, created_at and a payload. i want an in-memory version for tests and a sqlite version for real use, and a small service that cancels a job (only if it's not already finished). put it in packages/store/ with tests
