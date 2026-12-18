import { createApp } from "vue";
import { createRouter, createWebHistory } from "vue-router";
import App from "./App.vue";
import MarketView from "./views/MarketView.vue";
import TodayView from "./views/TodayView.vue";
import HoldingsView from "./views/HoldingsView.vue";
import DetailsView from "./views/DetailsView.vue";
import "./style.css";

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: "/", component: MarketView },
    { path: "/today", component: TodayView },
    { path: "/holdings", component: HoldingsView },
    { path: "/details", component: DetailsView },
  ],
});

createApp(App).use(router).mount("#app");
