// 本金、分批、手續費折扣、換股紀錄：存在網站的資料庫，換手機或電腦也一樣。
// 網站讀不到時先用這台裝置上次存的（localStorage），之後讀得到再存回去。
import { reactive, watch } from "vue";
import { api } from "./api.js";

const KEYS = ["capital", "capital_us", "stage4", "fee_discount", "core_swap"];
const DEFAULTS = { capital: null, capital_us: null, stage4: true, fee_discount: 0.6, core_swap: null };
export const FEE_RATE = 0.001425;

export const settings = reactive({ ...DEFAULTS, ...readLocal(), synced: false, error: "" });

function readLocal() {
  const out = {};
  try { Object.assign(out, JSON.parse(localStorage.getItem("settings") || "{}")); } catch { /* 壞掉就不用 */ }
  // 舊版只存在這台裝置的幾個欄位
  if (out.capital == null && localStorage.getItem("capital")) out.capital = Number(localStorage.getItem("capital"));
  if (out.capital_us == null && localStorage.getItem("capital_us")) out.capital_us = Number(localStorage.getItem("capital_us"));
  if (out.stage4 == null && localStorage.getItem("stage4")) out.stage4 = localStorage.getItem("stage4") !== "0";
  if (out.core_swap == null && localStorage.getItem("core_swap")) {
    try { out.core_swap = JSON.parse(localStorage.getItem("core_swap")); } catch { /* 略過 */ }
  }
  return out;
}
const pick = () => Object.fromEntries(KEYS.map((k) => [k, settings[k]]));

let loading = null;
export function loadSettings() {
  loading ??= api.get("/settings").then((s) => {
    const local = readLocal();
    // 網站上還沒存過、這台裝置有：把這台的搬上去
    const merged = { ...DEFAULTS, ...s };
    for (const k of KEYS) if (s[k] == null && local[k] != null) merged[k] = local[k];
    Object.assign(settings, merged, { synced: true, error: "" });
  }).catch((e) => { settings.error = e.message; loading = null; });
  return loading;
}

let timer;
watch(() => JSON.stringify(pick()), (v) => {
  localStorage.setItem("settings", v);
  if (!settings.synced) return;
  clearTimeout(timer);
  timer = setTimeout(() => api.put("/settings", pick()).then(() => { settings.error = ""; })
    .catch((e) => { settings.error = e.message; }), 600);
});

// 這筆錢扣掉手續費後能買幾股（零股也算）
export function sharesFor(budget, px) {
  if (!(budget > 0) || !(px > 0)) return 0;
  return Math.floor(budget / (px * (1 + FEE_RATE * (settings.fee_discount || 1))));
}
