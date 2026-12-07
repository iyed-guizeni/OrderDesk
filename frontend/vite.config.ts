import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// /api goes to the Python API (scripts/run_api.py), so the page and the API share one origin:
// the sandbox cookie is first-party and EventSource sends it, as behind CloudFront in production.
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: { "/api": { target: "http://127.0.0.1:8000", changeOrigin: false } },
  },
});
