import { reactive } from "vue";
// 後端在 Render 免費方案，閒置 15 分鐘會睡著，第一次打開要等它醒來（約 30～60 秒）
async function request(method, path, body) {
  const resp = await fetch(`/api${path}`, {
    method,
    headers: body ? { "content-type": "application/json" } : {},
    body: body ? JSON.stringify(body) : undefined,
  });
  if (resp.status === 401 && (resp.headers.get("content-type") || "").includes("json")) {
    const detail = await resp.clone().json().catch(() => ({}));
    if (detail.detail === "需要登入") window.location.reload(); // 登入過期，回到密碼頁
  }
  if (!resp.ok) {
    let msg = `${resp.status}`;
    try {
      const d = (await resp.json()).detail;
      // 422 時 detail 是一串欄位錯誤，挑出看得懂的那句
      msg = Array.isArray(d) ? d.map((x) => `${(x.loc || []).at(-1) ?? ""} ${x.msg ?? ""}`.trim()).join("；") : d || msg;
    } catch { /* 不是 JSON */ }
    throw new Error(msg);
  }
  return resp.json();
}

// 後端睡著時先給上次的數字（使用者 12/23：第一次打開很慢）：幾個主要頁面的 GET 先等一下下，太慢而且這台裝置存過，
// 就先回存的那份，同時把 waking 設成 true（App 顯示一行「先顯示上次的數字」）；真的回來後存起來、通知大家重讀。
// 只在「還沒有任何請求成功過」時才這樣做（醒了之後慢的請求照常等，不會一直重畫）；設定不走這條（免得舊的蓋掉新的）。
export const live = reactive({ waking: false, savedAt: null, freshReady: false });
const WAIT_MS = 2500;
const CACHED = ["/today", "/holdings", "/freshness", "/forward", "/paper"];
const KEY = (p) => `api:${p}`;
const resets = [];
export const onFresh = (fn) => resets.push(fn);
export function resetCaches() { resets.forEach((fn) => { try { fn(); } catch { /* 略過 */ } }); }
// 從背景回來很久：後端多半又睡了，讓主要頁面再先給上次的數字（審查 12/23）
export function markAsleep() { awake = false; }
let awake = false;
let waitingFresh = 0;
let anyFresh = false;
function save(p, data) {
  if (!CACHED.includes(p)) return;
  try { localStorage.setItem(KEY(p), JSON.stringify({ at: Date.now(), data })); } catch { /* 存不下就算了 */ }
}
function saved(p) {
  if (!CACHED.includes(p)) return null;
  try { return JSON.parse(localStorage.getItem(KEY(p)) || "null"); } catch { return null; }
}
function settle(ok) {
  waitingFresh -= 1;
  if (ok) anyFresh = true;
  if (waitingFresh > 0) return;
  live.waking = false;
  live.savedAt = null;
  if (!anyFresh) return;
  anyFresh = false;
  resets.forEach((fn) => { try { fn(); } catch { /* 略過 */ } });
  window.dispatchEvent(new Event("api-fresh"));
}
function getCached(p) {
  const net = request("GET", p).then((d) => { awake = true; save(p, d); return d; });
  const old = awake ? null : saved(p);
  if (!old) return net;
  const timer = new Promise((resolve) => setTimeout(() => resolve("timeout"), WAIT_MS));
  return Promise.race([net, timer]).then((r) => {
    if (r !== "timeout") return r;
    live.waking = true;
    live.savedAt = live.savedAt ? Math.min(live.savedAt, old.at) : old.at;
    waitingFresh += 1;
    net.then(() => settle(true), () => settle(false));
    return old.data;
  });
}

export const api = {
  get: (p) => getCached(p),
  post: (p, b) => request("POST", p, b),
  put: (p, b) => request("PUT", p, b),
  del: (p) => request("DELETE", p),
};

// /today 一次載入給分頁列和今天頁共用；出錯就丟掉快取，下次重抓
let todayPromise = null;
onFresh(() => { todayPromise = null; });
export function getToday(fresh = false) {
  if (fresh || !todayPromise) todayPromise = api.get("/today").catch((e) => { todayPromise = null; throw e; });
  return todayPromise;
}

export const pct = (x, digits = 1) => {
  if (x == null) return "—";
  const s = (x * 100).toFixed(digits);
  return Number(s) === 0 ? `${(0).toFixed(digits)}%` : `${x > 0 ? "+" : ""}${s}%`;
};
// 漲跌顏色：0 不上色
export const sign = (x, digits = 1) => (x == null || Number((x * 100).toFixed(digits)) === 0 ? "zero" : x > 0 ? "pos" : "neg");
export const money = (x) => (x == null ? "—" : Math.round(x).toLocaleString("zh-TW"));
export const price = (x) => (x == null ? "—" : Number(x).toLocaleString("zh-TW", { maximumFractionDigits: 2 }));
