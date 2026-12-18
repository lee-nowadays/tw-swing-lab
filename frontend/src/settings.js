// 本金、配法、分批、手續費折扣、換股紀錄：存在網站的資料庫，換手機或電腦也一樣。
// 網站讀不到時先用這台裝置上次存的（localStorage），之後讀得到再存回去。
// 兩台裝置同時開著時：存之前先重讀網站上的，只改這台動過的欄位，不會把另一台改的蓋掉。
import { reactive, watch } from "vue";
import { api } from "./api.js";

const KEYS = ["capital", "capital_us", "stage4", "fee_discount", "core_swap", "plan", "stocks_on", "rebalanced"];
const DEFAULTS = { capital: null, capital_us: null, stage4: true, fee_discount: 0.6, core_swap: null,
  plan: "half", stocks_on: false, rebalanced: null };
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

// 手續費折扣：6 折有人填 6、60 或 0.6，都當成 0.6
export function normDiscount(v) {
  let x = Number(v);
  if (!(x > 0)) return null;
  if (x > 10) x /= 100; else if (x > 1) x /= 10;
  return Math.min(1, Math.max(0.1, Math.round(x * 1000) / 1000));
}

let applying = false; // 從網站讀回來時不要當成這台改的
const dirty = new Set();
function apply(server, migrate) {
  const local = readLocal();
  const merged = { ...DEFAULTS, ...server };
  // 網站上還沒存過、這台裝置有：把這台的搬上去
  const stored = new Set(server._stored || KEYS.filter((k) => server[k] != null));
  if (migrate) for (const k of KEYS) if (!stored.has(k) && local[k] != null) { merged[k] = local[k]; dirty.add(k); }
  for (const k of dirty) merged[k] = settings[k] ?? merged[k];
  applying = true;
  Object.assign(settings, Object.fromEntries(KEYS.map((k) => [k, merged[k]])), { synced: true, error: "" });
  applying = false;
  if (dirty.size) schedule();
}

let loading = null;
// fresh：重新讀一次（換到這個分頁、或另一台裝置可能改過）
export function loadSettings(fresh = false) {
  if (fresh) loading = null;
  loading ??= api.get("/settings").then((s) => apply(s, true))
    .catch((e) => { settings.error = e.message; loading = null; });
  return loading;
}

let timer;
function schedule() {
  clearTimeout(timer);
  timer = setTimeout(save, 600);
}
async function save() {
  if (!dirty.size) return;
  const keys = [...dirty];
  try {
    const server = await api.get("/settings");
    const body = { ...DEFAULTS, ...Object.fromEntries(KEYS.map((k) => [k, server[k]])) };
    for (const k of keys) body[k] = settings[k];
    const saved = await api.put("/settings", body);
    keys.forEach((k) => dirty.delete(k));
    apply(saved, false);
  } catch (e) { settings.error = e.message; }
}

watch(() => JSON.stringify(pick()), (v, old) => {
  localStorage.setItem("settings", v);
  if (applying) return;
  const a = JSON.parse(v), b = JSON.parse(old || "{}");
  for (const k of KEYS) if (JSON.stringify(a[k]) !== JSON.stringify(b[k])) dirty.add(k);
  if (settings.synced) schedule();
});

// 這筆錢扣掉手續費後能買幾股（零股也算）
export function sharesFor(budget, px) {
  if (!(budget > 0) || !(px > 0)) return 0;
  return Math.floor(budget / (px * (1 + FEE_RATE * (settings.fee_discount || 1))));
}
// 賣掉這些股數，扣掉手續費和證交稅後拿回多少（ETF 稅 0.1%，股票 0.3%）
export function netSale(stockId, shares, px) {
  const gross = shares * px;
  const fee = Math.max(shares >= 1000 ? 20 : 1, Math.floor(gross * FEE_RATE * (settings.fee_discount || 1)));
  const tax = gross * (String(stockId).startsWith("00") ? 0.001 : 0.003);
  return gross - fee - tax;
}
