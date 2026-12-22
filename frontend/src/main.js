import { createApp } from "vue";
import { createRouter, createWebHistory } from "vue-router";
import App from "./App.vue";
import MarketView from "./views/MarketView.vue";
import ScreenView from "./views/ScreenView.vue";
import StockView from "./views/StockView.vue";
import PaperView from "./views/PaperView.vue";
import TodayView from "./views/TodayView.vue";
import HoldingsView from "./views/HoldingsView.vue";
import ExposureView from "./views/ExposureView.vue";
import DetailsView from "./views/DetailsView.vue";
import "./style.css";
import { setupPwa } from "./pwa.js";
import "./components/market/market.css";

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: "/", component: MarketView },
    { path: "/screen", component: ScreenView },
    { path: "/stock/:id?", component: StockView },
    // 「我的」：今天要做的事（「我的」預設頁）、模擬帳戶（策略自己跑）、前瞻檢查、持倉、部位分析、策略回測
    { path: "/today", component: TodayView },
    { path: "/paper", component: PaperView },
    // 前瞻檢查併進模擬帳戶頁最下面（使用者 12/22：看不出前瞻有什麼用）；舊網址轉過去
    { path: "/forward", redirect: { path: "/paper", hash: "#forward" } },
    { path: "/holdings", component: HoldingsView },
    { path: "/exposure", component: ExposureView },
    { path: "/details", component: DetailsView },
  ],
  scrollBehavior: (to, from, saved) => saved || (to.hash ? new Promise((ok) => setTimeout(() => ok({ el: to.hash, top: 60 }), 900)) : to.path !== from.path ? { top: 0 } : undefined),
});

createApp(App).use(router).mount("#app");
setupPwa();
