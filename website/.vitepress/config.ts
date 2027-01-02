import { defineConfig } from "vitepress";

const repo: string = "https://github.com/danielsmag/modular-factory-platform";

export default defineConfig({
  title: "mfactory",
  description: "Agent pipelines on GitHub repositories, run as Airflow runs DAGs.",
  lang: "en-US",
  base: "/modular-factory-platform/",
  appearance: "force-dark",
  cleanUrls: true,
  lastUpdated: true,
  srcExclude: ["README.md"],
  head: [
    ["link", { rel: "icon", type: "image/svg+xml", href: "/modular-factory-platform/logo.svg" }],
    ["meta", { name: "theme-color", content: "#04060c" }],
  ],
  themeConfig: {
    logo: { src: "/logo.svg", alt: "mfactory" },
    siteTitle: "mfactory",
    outline: { level: [2, 3], label: "On this page" },
    search: { provider: "local" },
    socialLinks: [{ icon: "github", link: repo }],
    editLink: {
      pattern: `${repo}/edit/master/website/:path`,
      text: "Edit this page on GitHub",
    },
    nav: [
      { text: "Get started", link: "/get-started/install" },
      { text: "Guides", link: "/guides/write-a-pipe" },
      { text: "Reference", link: "/reference/cli" },
    ],
    sidebar: [
      {
        text: "Get started",
        items: [
          { text: "What is mfactory", link: "/" },
          { text: "Install", link: "/get-started/install" },
          { text: "First job", link: "/get-started/first-job" },
          { text: "Upgrade", link: "/get-started/upgrade" },
        ],
      },
      {
        text: "Concepts",
        items: [
          { text: "Home", link: "/concepts/home" },
          { text: "Projects", link: "/concepts/projects" },
          { text: "Pipes", link: "/concepts/pipes" },
          { text: "Jobs", link: "/concepts/jobs" },
          { text: "Agents", link: "/concepts/agents" },
          { text: "Connections", link: "/concepts/connections" },
          { text: "Policies", link: "/concepts/policies" },
        ],
      },
      {
        text: "Guides",
        items: [
          { text: "Write a pipe", link: "/guides/write-a-pipe" },
          { text: "Write and deploy an agent", link: "/guides/write-and-deploy-an-agent" },
          { text: "GitHub and Jira", link: "/guides/github-and-jira" },
          { text: "Web UI", link: "/guides/web-ui" },
          { text: "MCP and skills", link: "/guides/mcp-and-skills" },
          { text: "People, teams, desks", link: "/guides/people-teams-desks" },
        ],
      },
      {
        text: "Reference",
        items: [
          { text: "CLI", link: "/reference/cli" },
          { text: "MCP tools", link: "/reference/mcp" },
          { text: "SDK", link: "/reference/sdk" },
          { text: "platform.toml", link: "/reference/platform-toml" },
          { text: "Environment variables", link: "/reference/environment" },
          { text: "API", link: "/reference/api" },
        ],
      },
      {
        text: "Operations",
        items: [
          { text: "Compose services", link: "/operations/compose" },
          { text: "Access from other machines", link: "/operations/remote-access" },
          { text: "Backup and restore", link: "/operations/backup" },
          { text: "Budgets", link: "/operations/budgets" },
          { text: "Audit log", link: "/operations/audit-log" },
          { text: "Sandbox", link: "/operations/sandbox" },
          { text: "Scheduler", link: "/operations/scheduler" },
          { text: "Secrets", link: "/operations/secrets" },
        ],
      },
    ],
    footer: {
      message: "GPL-3.0-only",
      copyright: "mfactory",
    },
  },
});
