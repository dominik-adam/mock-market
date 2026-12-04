import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// In dev, the API runs on :8765 (uvicorn); the built app is served by FastAPI itself.
export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      "/api": { target: "http://127.0.0.1:8765", changeOrigin: false },
      "/health": "http://127.0.0.1:8765",
    },
  },
  build: { chunkSizeWarningLimit: 600 },
});
