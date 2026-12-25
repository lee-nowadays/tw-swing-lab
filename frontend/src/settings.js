// 本金、配法、分批、手續費折扣、換股紀錄：存在網站的資料庫，換手機或電腦也一樣。
// 網站讀不到時先用這台裝置上次存的（localStorage），之後讀得到再存回去。
// 兩台裝置同時開著時：存之前先重讀網站上的，只改這台動過的欄位，不會把另一台改的蓋掉。
import { reactive, watch } from "vue";
import { api } from "./api.js";
import { migratedPlan } from "./site.js";
import { cleanNumber, numberProblem } from "./fields.js";

// core_swap：換檔進行中（從哪一檔換到哪一檔、要賣幾股、賣了幾股、賣得多少錢）
// sleeve：「跟規則的那份」最後一次換完是哪一檔；rebal：今年 1 月算好的調回單（算好就不變）
// （core_swap、sleeve、rebal、stage4 第七輪起不再用：網站不對 0050／00631L 出買賣卡；欄位留著，舊資料讀得進來）
// plan_note：之前選了已拿掉的配法，看過說明就存 LEGACY_SEEN
// holdings_done：按過「台股都登記完了」（今天頁在那之前一直提醒先登記）
const KEYS = ["capital", "capital_us", "stage4", "fee_discount", "core_swap", "plan", "rebalanced", "sleeve", "rebal", "plan_note",
  "holdings_done", "qqq_follow"];
const DEFAULTS = { capital: null, capital_us: null, stage4: true, fee_discount: 0.6, core_swap: null,
  plan: "half", rebalanced: null, sleeve: null, rebal: null, plan_note: null, holdings_done: false, qqq_follow: null };
export { FEE_RATE } from "./fees.js";
import { FEE_RATE, fee as feeOf, sellTax } from "./fees.js";

// known：知道使用者的設定了（這台裝置存過，或從網站讀到）；unsaved：這台改了、還沒存上網站
const UNSAVED = "settings_unsaved";
export const settings = reactive({ ...DEFAULTS, ...readLocal(), synced: false, error: "", known: hasLocal(), unsaved: false });

function hasLocal() { try { return !!localStorage.getItem("settings"); } catch { return false; } }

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
// 欄位打的字：2.8折、２．８ 都認得；空白是 null，看不懂的是 NaN（欄位會放回原本的數字，要說一聲）
export const parseZhe = (s) => {
  const t = cleanNumber(s).replace(/折$/, "");
  return !t ? null : numberProblem(t) || !normDiscount(t) ? NaN : Number(t);
};
// 0.285 → 2.85：寫成幾折。存到小數第三位，寫兩位才不會看起來被改掉
export const discountZhe = (x) => Math.round(Number(x) * 1000) / 100;

// 上一次和網站一致的值：和它不一樣的欄位才算「這台改的」，存的時候只送這些
// 還沒讀到網站之前先跟這台原本存的比，不然改一欄會把每一欄都當成這台改的
let lastServer = Object.fromEntries(KEYS.map((k) => [k, JSON.stringify(settings[k])]));
// 上次開著時改了、沒存成功的也算（以前重新整理就被網站上的舊值蓋掉）
const dirty = new Set(readUnsaved());
function readUnsaved() {
  try { return JSON.parse(localStorage.getItem(UNSAVED) || "[]").filter((k) => KEYS.includes(k)); } catch { return []; }
}
function keepUnsaved(keys = [...dirty]) {
  settings.unsaved = dirty.size > 0;
  try { if (keys.length) localStorage.setItem(UNSAVED, JSON.stringify(keys)); else localStorage.removeItem(UNSAVED); } catch { /* 存不下就算了 */ }
}
function apply(server, migrate) {
  const local = readLocal();
  const merged = { ...DEFAULTS };
  for (const k of KEYS) {
    // 舊版網站不認得的欄位（例如配法）不會回傳：留著這台的
    merged[k] = k in server ? server[k] : settings[k] ?? DEFAULTS[k];
  }
  const stored = new Set(server._stored || KEYS.filter((k) => k in server && server[k] != null && server[k] !== DEFAULTS[k]));
  if (migrate) {
    // 網站上還沒存過、這台裝置有：把這台的搬上去
    for (const k of KEYS) if (!stored.has(k) && local[k] != null && JSON.stringify(local[k]) !== JSON.stringify(merged[k])) { merged[k] = local[k]; dirty.add(k); }
    // 網站上沒存過配法：用這台裝置存的，兩邊都沒有就是現況 half（site.js migratedPlan）。
    // 以前會把「填過本金、沒選過配法」的人設成已拿掉的 stocks，現在不會（審查中-3）。
    const mp = migratedPlan(stored.has("plan"), local.plan);
    if (mp) { merged.plan = mp; dirty.add("plan"); }
  }
  for (const k of dirty) merged[k] = k in localEdits ? localEdits[k] : merged[k];
  lastServer = Object.fromEntries(KEYS.map((k) => [k, JSON.stringify(k in server ? server[k] : merged[k])]));
  for (const k of dirty) lastServer[k] = undefined;
  Object.assign(settings, Object.fromEntries(KEYS.map((k) => [k, merged[k]])), { synced: true, known: true, error: "" });
  // 值和預設一樣時下面的 watch 不會動，這裡要自己存，下次打開才知道這台讀過（known）
  try { localStorage.setItem("settings", JSON.stringify(pick())); } catch { /* 略過 */ }
  keepUnsaved();
  if (dirty.size) schedule();
}
const localEdits = Object.fromEntries([...dirty].map((k) => [k, settings[k]]));
settings.unsaved = dirty.size > 0;

let loading = null;
// fresh：重新讀一次（換到這個分頁、或另一台裝置可能改過）。回傳有沒有讀到
export function loadSettings(fresh = false) {
  if (fresh) loading = null;
  loading ??= api.getNow("/settings").then((s) => { apply(s, true); return true; })
    .catch((e) => { settings.error = e.message; loading = null; return false; });
  return loading;
}

// 這台裝置存過就不用等網站（第一次打開很慢，標題和紅點不要被設定卡住）；沒存過才等
export function settingsKnown() {
  const p = loadSettings();
  return settings.known ? Promise.resolve() : p;
}

let timer;
let tries = 0;
const RETRY_MS = [5000, 20000, 60000]; // 存失敗後隔幾秒再試；都不行就等下次改或下次打開
function schedule(ms = 600) {
  clearTimeout(timer);
  timer = setTimeout(save, ms);
}
let queue = Promise.resolve(true);
function save() { return (queue = queue.then(saveOnce)); }
async function saveOnce() {
  clearTimeout(timer);
  if (!settings.synced) { // 還沒讀到網站上的：先讀，才知道哪些是這台改的
    await loadSettings();
    if (!settings.synced) { again(); return false; }
  }
  if (!dirty.size) return true;
  const keys = [...dirty];
  try {
    const server = await api.getNow("/settings");
    const body = { ...DEFAULTS, ...Object.fromEntries(KEYS.filter((k) => k in server).map((k) => [k, server[k]])) };
    for (const k of keys) body[k] = settings[k];
    const saved = await api.put("/settings", body);
    keys.forEach((k) => { if (JSON.stringify(settings[k]) === JSON.stringify(body[k])) { dirty.delete(k); delete localEdits[k]; } });
    tries = 0;
    apply({ ...body, ...saved }, false);
    return true;
  } catch (e) {
    settings.error = e.message;
    // 網站不收的值不留到下次打開，不然之後每一次存都會被它卡住（401 登入過期、429 太頻繁和值無關，要留著）
    if (e.status === 400 || e.status === 422) keepUnsaved([]);
    else again();
    return false;
  }
}
function again() { if (dirty.size && tries < RETRY_MS.length) schedule(RETRY_MS[tries++]); }
// 現在就存，回傳有沒有存到網站上（按了按鈕要馬上說結果的地方用）
export function saveNow() { mark(); tries = 0; return save(); }

// 看哪幾欄和網站上的不一樣，記下來（重新整理也留著）
function mark() {
  const a = pick();
  let changed = false;
  for (const k of KEYS) {
    if (JSON.stringify(a[k]) !== lastServer[k]) { dirty.add(k); localEdits[k] = a[k]; changed = true; }
  }
  if (changed) keepUnsaved();
  return changed;
}
watch(() => JSON.stringify(pick()), (v) => {
  try { localStorage.setItem("settings", v); } catch { /* 存不下也要繼續同步到伺服器 */ }
  if (mark()) { tries = 0; schedule(); }
});

// 這筆錢扣掉手續費後能買幾股（零股也算）
export function sharesFor(budget, px) {
  if (!(budget > 0) || !(px > 0)) return 0;
  return Math.floor(budget / (px * (1 + FEE_RATE * (settings.fee_discount || 1))));
}
// 賣掉這些股數，扣掉手續費和證交稅後拿回多少（ETF 稅 0.1%，股票 0.3%）
export function netSale(stockId, shares, px) {
  const gross = shares * px;
  return gross - feeOf(gross, shares, settings.fee_discount) - sellTax(gross, stockId);
}
