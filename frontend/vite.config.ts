import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  server: {
    host: true,
    port: 6501,
    proxy: {
      "/api": { target: "http://localhost:6500", changeOrigin: true },
    },
  },
});
