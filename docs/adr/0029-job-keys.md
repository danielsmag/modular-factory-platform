# 0029: A job is named by one key, unique across the platform

- Status: accepted, 2026-12-28
- Replaces decision 5 of [0002](0002-issue-jobs.md).

## Context

A job was shown as `hello-world #3`, its number within its project. The number alone named nothing, and links and MCP
tools used another one, the job's id in the database.

## Decision

1. A job's key is `MF-<id>`, such as `MF-57`, made from its database id. It is not stored: every job has one already.
2. The key is the only name people see: on the pages, in comments on issues and tickets, in commits, pull requests and
   logs. The project is written beside it where it helps.
3. A new job's branch is `factory/MF-57`. A job that already has a branch keeps it.
4. API paths keep the integer id. The MCP tools and the Jobs page's address take the key or the id.

## Consequences

- Keys have gaps within a project, and a key does not say which project a job is in.
- The per-project `number` stays in the database and in API answers, but nothing shows it.
- Comments, commits and pull requests already written keep the old name.
- A Jira site with a project keyed `MF` may link these keys to its tickets.
