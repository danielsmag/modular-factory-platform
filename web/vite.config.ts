import react from "@vitejs/plugin-react";
import { defineConfig, loadEnv } from "vite";

// The dashboard asks its own origin for /projects.json, /queue.json, /planner.json,
// /projects/<id>/… and, for one project, /jobs/…. In development Vite answers the page and
// forwards those routes to the API (packages/api, or modular-factory's `mfactory dashboard`).
export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), "");
  const target = env.API_URL || "http://127.0.0.1:4747";
  return {
    plugins: [react()],
    server: {
      host: "127.0.0.1",
      port: 5173,
      proxy: {
        "^/(projects|queue\\.json|planner\\.json|jobs/|api/)": {
          target,
          changeOrigin: false,
        },
      },
    },
  };
});
