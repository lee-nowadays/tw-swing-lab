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
import ForwardView from "./views/ForwardView.vue";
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
    { path: "/forward", component: ForwardView },
    { path: "/holdings", component: HoldingsView },
    { path: "/exposure", component: ExposureView },
    { path: "/details", component: DetailsView },
  ],
  scrollBehavior: (to, from, saved) => saved || (to.path !== from.path ? { top: 0 } : undefined),
});

createApp(App).use(router).mount("#app");
setupPwa();
