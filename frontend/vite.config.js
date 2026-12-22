import { defineConfig } from "vite";
import vue from "@vitejs/plugin-vue";

// 本機開發：npm run dev，/api 轉到 uvicorn（http://127.0.0.1:8000）
export default defineConfig({
  plugins: [vue()],
  server: { proxy: { "/api": "http://127.0.0.1:8000" } },
  // 圖表、Vue 各自一包：改網站內容時這幾包不變，手機可以用快取
  build: {
    rollupOptions: {
      output: {
        manualChunks(id) {
          // Naive UI 不另外綁成一包：讓每一頁只載入它用到的元件（日期選擇器只有持倉頁用）
          if (id.includes("node_modules/lightweight-charts")) return "charts";
          if (id.includes("node_modules/vue") || id.includes("node_modules/@vue")) return "vue";
          return undefined;
        },
      },
    },
  },
});
