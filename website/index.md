---
layout: home
hero:
  name: mfactory
  text: Agent pipelines on GitHub repositories
  tagline: One core library, and the ways in to it. It runs in Docker, as Airflow does.
  image:
    src: /logo.svg
    alt: mfactory
  actions:
    - theme: brand
      text: Install
      link: /get-started/install
    - theme: alt
      text: First job
      link: /get-started/first-job
    - theme: alt
      text: GitHub
      link: https://github.com/danielsmag/modular-factory-platform
features:
  - title: Home repository
    details: platform.toml, projects/, agents/ and policies/. Keep it in git. Secrets stay in .env.
    link: /concepts/home
  - title: Pipes and jobs
    details: A pipe is a YAML or Python declaration. A job is one run of a pipe, with a key such as MF-57.
    link: /concepts/pipes
  - title: Agents
    details: Defaults ship with the app. Drafts live in the home. Jobs run the last deployed snapshot.
    link: /concepts/agents
  - title: Ways in
    details: Web page, HTTP API, MCP tools, and mfactory-cli for evals and deploys.
    link: /guides/web-ui
---
