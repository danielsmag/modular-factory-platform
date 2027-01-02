---
tags: [python-best-practices]
max_turns: 20
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Skill, Write, Edit, Bash]
---

i'm adding an executors module to our factory platform. need a job executor abstraction with two implementations, a local subprocess one and a docker one, picked by a name from config (like "local" or "docker"). also add retry with configurable backoff when an executor fails. write it as python in packages/executors/ and include a couple of pytest tests
