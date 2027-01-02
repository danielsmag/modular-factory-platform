# platform.toml

The home's settings. Secrets never go here. An environment variable `MFACTORY__<SECTION>__<KEY>` wins over this file.

The starter file lists every setting as a comment. This page is the same set, for reading.

## auth

```toml
[auth]
# login = true        # on by default
# session_days = 14
```

## github

```toml
[github]
# api_url = "https://api.github.com"   # GitHub Enterprise: https://HOST/api/v3
```

## refresh

```toml
[refresh]
# seconds = 60   # how often each project's repository is checked for a new commit
```

The scheduler also polls every `[refresh] seconds`.

## issues

```toml
[issues]
# label = "factory"
# public_url = ""     # the page's address, so comments can link to the job
# authors = "anyone"  # or "users", "team"
```

## jira

```toml
[jira]
# enabled = true
# label = "factory"   # default: [issues] label
# sprint = "open"
# statuses = ["Selected for Development"]

# [jira.move]
# build = "In Development"
# review = "Code Review"
# done = "Done"
```

## sandbox

```toml
[sandbox]
# url = "http://mfactory-sandbox:8790"
# command_timeout_seconds = 600
# output_kb = 64
# workspace_hours = 24
```

The token is `MFACTORY_SANDBOX_TOKEN` in `.env`.

## connections

```toml
[connections]
# stores = ["env", "postgres"]
# default = "postgres"
# aws_region = ""
# aws_prefix = "mfactory/connections/"
```

## policies

```toml
[policies]
# mode = "enforce"   # "log" refuses nothing, and a run's trace says what would have been refused
```

## planner

```toml
[planner]
# enabled = true      # false turns the planner off, the panel and the scans
# scan_minutes = 30   # how long after one comparison of the open jobs the next may start; 0 never compares them
# max_tasks = 20      # how many scheduled questions one user may have; 0 turns them off
```

## prices

What a model costs, in dollars per million tokens, shown as a run's estimated cost. [Budgets](/operations/budgets) sum it, and a model with no price is left out of them.

```toml
# [prices."openai:gpt-5"]
# input = 1.25
# output = 10.0
# cache_read = 0.125
```

## trace

```toml
[trace]
# keep_days = 30
# otlp_content = false
```

## server

`[server]` is unused in Docker, where the port is `MFACTORY_PORT` in `.env`. It is kept so older homes still load.
