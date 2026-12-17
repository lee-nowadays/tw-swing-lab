import { defineConfig } from "vite";
import vue from "@vitejs/plugin-vue";

// 本機開發：npm run dev，/api 轉到 uvicorn（http://127.0.0.1:8000）
export default defineConfig({
  plugins: [vue()],
  server: { proxy: { "/api": "http://127.0.0.1:8000" } },
});
