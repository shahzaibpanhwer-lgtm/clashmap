/// <reference types="vitest/config" />
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// In development the API is proxied, so the app always calls a same-origin
// "/api" — exactly as in production, where Firebase Hosting rewrites /api/**
// to Cloud Run. No CORS, no environment-specific URLs in the code.
const API = process.env.CLASHMAP_API ?? "http://127.0.0.1:8000";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: { port: 5173, proxy: { "/api": API } },
  preview: { port: 4173, proxy: { "/api": API } },
  test: { environment: "jsdom" },
});
