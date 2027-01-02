import { createApp } from "vue";
import { START_LOCATION, createRouter, createWebHistory } from "vue-router";
import App from "./App.vue";
import "./style.css";
import { setupPwa } from "./pwa.js";
import { market, marketOfPath, setMarket, stockLink } from "./market.js";
import { isUs } from "./holdings.js";
import { whenTall } from "./scroll.js";
import { backClosesSheets } from "./sheets.js";
import "./components/market/market.css";

// 每一頁分開載入（Naive UI 換上之後整包變大，先只載入打開的那一頁）
const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: "/", component: () => import("./views/MarketView.vue") },
    { path: "/screen", component: () => import("./views/ScreenView.vue") },
    { path: "/stock/:id?", component: () => import("./views/StockView.vue") },
    { path: "/us", component: () => import("./views/UsMarketView.vue") },
    { path: "/us/screen", component: () => import("./views/UsScreenView.vue") },
    { path: "/us/stock/:id?", component: () => import("./views/UsStockView.vue") },
    // 「我的」：今天（「我的」預設頁）、模擬帳戶（策略自己跑）、隔日沖、持倉、資產、部位分析
    { path: "/today", component: () => import("./views/TodayView.vue") },
    { path: "/paper", component: () => import("./views/PaperView.vue") },
    { path: "/overnight", component: () => import("./views/OvernightView.vue") }, // 隔日沖三版每天的結果（使用者 12/31）
    { path: "/holdings", component: () => import("./views/HoldingsView.vue") },
    { path: "/money", component: () => import("./views/MoneyView.vue") }, // 資產：現金、信貸、風險線（使用者 12/26）
    { path: "/exposure", component: () => import("./views/ExposureView.vue") },
    // Claude 看的，不在選單裡（full.js、site.js CLAUDE_TABS）
    { path: "/details", component: () => import("./views/DetailsView.vue") },
    { path: "/forward", component: () => import("./views/ForwardView.vue") },
    { path: "/:other(.*)*", redirect: "/" }, // 打錯網址：以前是空白頁
  ],
  // 網址沒變的返回是關面板（sheets.js），本來就在原位
  scrollBehavior: (to, from, saved) => saved ? to.fullPath !== from.fullPath && whenTall(saved) : (to.hash ? new Promise((ok) => setTimeout(() => ok({ el: to.hash, top: 60 }), 900)) : to.path !== from.path ? { top: 0 } : undefined),
});
backClosesSheets(router); // 面板開著時按返回：關面板，不離開這一頁

// 台股、美股的開關跟著網址走。打開網站的第一頁（主畫面圖示都是 /）回到上次看的那一邊
router.beforeEach((to, from) => {
  if (from === START_LOCATION && to.path === "/" && !to.fullPath.includes("?") && market.us) return "/us";
  const id = String(to.params.id || "");
  if (id && isUs(id) !== to.path.startsWith("/us/")) return stockLink(id); // 代號是另一邊的：轉到那一邊的個股頁
  return true;
});
router.afterEach((to, from, failure) => { const m = marketOfPath(to.path); if (m && !failure) setMarket(m); });

// 換新版後，還開著的舊畫面點沒開過的頁：檔名已經變了，抓不到就整頁重新打開那一頁（一分鐘內只試一次，免得一直重來）
router.onError(async (e, to) => {
  if (!navigator.onLine || !/import|module|preload|MIME/i.test(e?.message || "")) return;
  const last = Number(sessionStorage.getItem("reopened") || 0);
  if (Date.now() - last < 60000) return;
  // 先問網站現在是哪一版：連不上、或還是這一版（只是訊號斷一下），就留在原來的畫面；一開始就空白的才重開
  const mine = document.querySelector("script[type=module][src]")?.getAttribute("src") || "";
  const html = await fetch("/", { cache: "no-store" }).then((r) => (r.ok ? r.text() : null), () => null);
  if (html == null || (html.includes(mine) && router.currentRoute.value.matched.length)) return;
  sessionStorage.setItem("reopened", String(Date.now()));
  location.assign(to.fullPath);
});

createApp(App).use(router).mount("#app");
setupPwa();
