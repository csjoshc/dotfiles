// How av/runtime.py builds the board client, from a copy of av/web and av/client. The manifest names the
// built file of each entry for what serves dist/, and a relative base lets that be under any path.
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  base: "./",
  plugins: [react()],
  build: {
    manifest: true,
    rolldownOptions: { input: ["src/main.jsx", "src/riddle/main.jsx"] },
  },
});
