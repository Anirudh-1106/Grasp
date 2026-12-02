import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

const API = process.env.GRASP_API ?? "http://localhost:8000";
const apiPaths = ["/dashboard", "/detect", "/decide", "/interventions", "/copilot", "/prove", "/me", "/tutor",
  "/checks", "/learners", "/consent", "/privacy", "/xapi", "/health"];

// Built into dist/ and served by the API at /app. In dev, API calls are proxied.
export default defineConfig({
  base: "/app/",
  plugins: [react()],
  server: { port: 5173, proxy: Object.fromEntries(apiPaths.map((p) => [p, API])) },
});
