# website

User documentation for mfactory, built with VitePress and published to GitHub Pages.

```bash
cd website
npm install
npm run docs:dev       # http://localhost:5173/modular-factory-platform/
npm run docs:build     # website/.vitepress/dist
npm run docs:preview
```

From the repository root: `make docs` and `make docs-build`.

The live site is https://danielsmag.github.io/modular-factory-platform/. GitHub Pages must use GitHub Actions as the source (Settings → Pages). Architecture notes stay in [`docs/`](../docs/).
