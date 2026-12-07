import { defineConfig } from "vite";
import tailwind from "@tailwindcss/vite";

export default defineConfig({
  plugins: [tailwind()],
  cacheDir: "/tmp/dpr-sentinel-vite",
  server: { proxy: { "/api": "http://api:8000" } },
});
