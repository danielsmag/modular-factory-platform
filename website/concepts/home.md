# Home

The home repository is where you manage the platform, as `AIRFLOW_HOME` is for Airflow. Docker Compose mounts it into the platform.

Commands find it by `MFACTORY_HOME`, else the nearest folder upward with `platform.toml`.

## Layout

```
my-home/
  platform.toml
  projects/          # GitHub repositories the platform follows
  agents/            # drafts: extend a default, or add your own
  policies/          # which tools an agent may call
  docker-compose.yaml
  .env               # secrets; git ignores it
```

`mfactory-init` writes missing starter files on the first `up`. A new home also gets the skills for a coding tool.

## What belongs in git

`platform.toml`, `projects/`, `agents/` and `policies/` are meant for git. Secrets never go there. They go in `.env`, or in Settings → Connections.

## Settings

`platform.toml` holds the platform's settings: sign-in, GitHub, refresh, issues, Jira, connections, policies, prices, traces. An environment variable `MFACTORY__<SECTION>__<KEY>` wins over the file, as `AIRFLOW__SECTION__KEY` does over `airflow.cfg`.

See [platform.toml](/reference/platform-toml).

## Next

- [Projects](/concepts/projects)
- [Install](/get-started/install)
