# Working on the web page

React, TypeScript and Vite. The rules in the [root AGENTS.md](../AGENTS.md) apply here too.

- `src/views/` holds the views, one typed module each. Write new views there. `src/legacy/dashboard.ts` is the old
  renderer, which is not type-checked and is being replaced: only mount a view from it, and do not add to it.
- `src/components/` is the page shell, in React. The views are plain TypeScript that builds the DOM.
- Look in `src/lib/` first: `dom.ts` makes elements, `api.ts` calls the API, `table-box.ts` is a table with search and
  filters, `side-panel.ts` is the panel beside a page.
- Styles are in `src/styles/dashboard.css`. Use its variables and classes before you add new ones.
- Build it as a standard admin tool, with Airflow as the model: a dropdown to pick a type, a hover menu in the sidebar
  to reach a page. Copy the pattern of an existing view before you design a new control.
- Put text from the API on the page as text, never as HTML.
- A new top-level route of the API has to be added to the proxy in `vite.config.ts`.

There are no frontend tests. Run `npm run build`, then look at the page in a browser
(`.claude/skills/check-web/SKILL.md` says how) before you call a change done.
