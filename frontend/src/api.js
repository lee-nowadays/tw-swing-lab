import { reactive } from "vue";
// 後端在 Render 免費方案，閒置 15 分鐘會睡著，第一次打開要等它醒來（約 30～60 秒）

// 說人話的錯誤：status＝HTTP 狀態（完全連不上是 0）；down＝整個後端連不上，不是這一個請求自己的問題
function fail(text, status, down = false) { return Object.assign(new Error(text), { status, down }); }
const NO_NET = "無法連線";
const NO_BACKEND = "網站沒有回應，請稍後再試";
const BAD_INPUT = "輸入內容有誤，請檢查後再試", HAN = /[\u4e00-\u9fff]/;

// 持倉或賣出紀錄改好了（用講的寫進去也算）：資產頁的提醒要重讀（moneystore.js）
const traded = [];
export const onTrade = (fn) => traded.push(fn);

// 回傳 { data, at }：at 有值＝service worker 連不上、拿上次存的來頂（x-offline），at 是那份的時間
async function request(method, path, body, ms) {
  if (method !== "GET" && !/^\/voice\/(?!confirm)/.test(path)) touched[root(path)] = Date.now();
  let resp;
  try {
    resp = await fetch(`/api${path}`, {
      method,
      headers: body ? { "content-type": "application/json" } : {},
      body: body ? JSON.stringify(body) : undefined,
      signal: ms ? AbortSignal.timeout(ms) : undefined,
    });
  } catch { throw fail(NO_NET, 0, true); }
  if (resp.status === 401 && (resp.headers.get("content-type") || "").includes("json")) {
    const detail = await resp.clone().json().catch(() => ({}));
    if (detail.detail === "需要登入") window.location.reload(); // 登入過期，回到密碼頁
  }
  if (!resp.ok) {
    let msg = "";
    try {
      const d = (await resp.json()).detail;
      // 422 時 detail 是一串欄位錯誤：只留後端自己寫的中文，欄位名和英文不給使用者看
      msg = Array.isArray(d) ? [...new Set(d.map((x) => String(x.msg ?? "").replace(/^Value error, /, "")).filter((x) => HAN.test(x)))].join("；") : String(d || "");
    } catch { /* 不是 JSON */ }
    if (resp.status < 500) throw fail(HAN.test(msg) ? msg : [400, 422].includes(resp.status) ? BAD_INPUT : `發生錯誤（${resp.status}）`, resp.status);
    // 5xx：後端自己寫的中文說明才照用，其他（502、Internal Server Error）看不懂
    throw fail(HAN.test(msg) ? msg : NO_BACKEND, resp.status, resp.status >= 502);
  }
  if (method !== "GET" && /^\/(holdings|trades|voice\/confirm)\b/.test(path)) traded.forEach((fn) => fn());
  let data;
  try { data = await resp.json(); } catch { throw fail(NO_BACKEND, resp.status, true); }
  return { data, at: resp.headers.get("x-offline") ? Date.parse(resp.headers.get("date")) || 1 : 0 };
}

// 後端睡著時先給上次的數字（使用者 12/23：第一次打開很慢）：幾個主要頁面的 GET 先等一下下，太慢或連不上、而且這台裝置存過，
// 就先回存的那份。waking＝還在等（App 顯示「先顯示上次的數字」），真的回來後存起來、通知大家重讀；
// failed＝等完還是連不上，畫面上是 savedAt 那時的數字（App 留著那行，給「再試一次」）。
// 太慢才先給舊的，只在「還沒有任何請求成功過」時這樣做（醒了之後慢的請求照常等，不會一直重畫）；設定不走這條（免得舊的蓋掉新的）。
export const live = reactive({ waking: false, failed: false, savedAt: null, freshReady: false, old: {} });
const WAIT_MS = 2500;
const CACHED = ["/today", "/holdings", "/trades", "/freshness", "/forward", "/paper", "/overnight", "/overnight-vote", "/overnight-ai", "/dashboard", "/us/dashboard"];
const BIG = ["/dashboard", "/us/dashboard"]; // 市場首頁那兩份最大：手機空間不夠時先丟它們，持倉要留著
// 每一頁的數字是哪幾個來的。沒列的（個股、選股、資產…）沒有上次的可以先給，不能說「先顯示上次的數字」
const SHOWS = { "/": ["/dashboard"], "/us": ["/us/dashboard"], "/today": ["/today", "/holdings"], "/holdings": ["/holdings", "/trades"],
  "/paper": ["/paper"], "/overnight": ["/overnight", "/overnight-vote", "/overnight-ai"], "/forward": ["/forward"] };
// 這一頁現在看到的是哪時存的；都是最新的、或什麼都還沒有就是 null
export function shownAt(path) {
  const at = (SHOWS[path] || []).map((p) => live.old[p]).filter(Boolean);
  return at.length ? Math.min(...at) : null;
}
const KEY = (p) => `api:${p}`;
const resets = [];
export const onFresh = (fn) => resets.push(fn);
export function resetCaches() { resets.forEach((fn) => { try { fn(); } catch { /* 略過 */ } }); }
// 從背景回來很久：後端多半又睡了，讓主要頁面再先給上次的數字（審查 12/23）
export function markAsleep() { awake = false; }
let awake = false;
let waiting = 0;
let anyFresh = false;
const old = new Map(); // 畫面上現在是舊數字的那幾個 → 那份的時間

// 這次開著的時候改過的東西，改之前存的那份就不能再拿來頂（賣出會同時改持倉和賣出紀錄；用講的寫進去也會改持倉）
const touched = {};
const root = (p) => p.split(/[/?]/)[1].replace(/^(trades|voice)$/, "holdings");
const stillGood = (p, at) => at > (touched[root(p)] || 0);

function save(p, data) {
  if (!CACHED.includes(p)) return;
  const put = () => { try { localStorage.setItem(KEY(p), JSON.stringify({ at: Date.now(), data })); return true; } catch { return false; } };
  if (put() || BIG.includes(p)) return; // 存不下就算了；存不下的那次不會動到原本存的
  for (const k of BIG) localStorage.removeItem(KEY(k));
  put();
}
function saved(p) {
  if (!CACHED.includes(p)) return null;
  try {
    const x = JSON.parse(localStorage.getItem(KEY(p)) || "null");
    return x && stillGood(p, x.at) ? x : null;
  } catch { return null; }
}
// 拿一份：新的（at＝0）、連不上時上次存的（at＝那時），或丟錯
async function fetchOne(p) {
  try {
    const r = await request("GET", p);
    if (r.at && !stillGood(p, r.at)) throw fail(NO_NET, 0, true);
    if (!r.at) { awake = true; save(p, r.data); }
    return r;
  } catch (e) {
    const x = e.down ? saved(p) : null;
    if (!x) throw e;
    return x;
  }
}
function note(p, at) { if (at) old.set(p, at); else old.delete(p); sync(); }
function sync() {
  live.waking = waiting > 0;
  live.failed = !waiting && old.size > 0;
  live.old = Object.fromEntries(old);
  live.savedAt = old.size ? Math.min(...old.values()) : null;
  if (waiting) return;
  if (old.size || anyFresh) resetCaches(); // 舊的不要留在共用的快取裡，下次打開要重抓
  if (!anyFresh) return;
  anyFresh = false;
  window.dispatchEvent(new Event("api-fresh"));
}
function later(p, net) {
  waiting += 1;
  net.then((r) => { waiting -= 1; if (!r.at) anyFresh = true; note(p, r.at); }, () => { waiting -= 1; sync(); });
}
function getCached(p) {
  const net = fetchOne(p);
  const done = (r) => { note(p, r.at); return r.data; };
  const x = awake ? null : saved(p);
  if (!x) return net.then(done);
  // 已經知道後端在睡就不用每個都再等一次
  const timer = new Promise((resolve) => setTimeout(() => resolve(null), live.waking ? 0 : WAIT_MS));
  return Promise.race([net, timer]).then((r) => {
    if (r) return done(r);
    later(p, net);
    note(p, x.at);
    return x.data;
  });
}
// 「再試一次」：只重抓畫面上是舊的那幾個，抓到了走 api-fresh（有表單開著就不重畫）
export function retryOld() {
  if (waiting) return;
  for (const p of [...old.keys()]) later(p, fetchOne(p));
  sync();
}
// 換頁：前一頁沒抓到的不算這一頁的，這一頁自己會再抓
export function forgetOld() { if (!waiting) { old.clear(); sync(); } }

export const api = {
  get: (p) => getCached(p),
  // 只要網站上現在的，不拿存過的頂（設定要先讀再存，讀到舊的會蓋掉別台改的）
  getNow: (p) => request("GET", p).then((r) => { if (r.at) throw fail(NO_NET, 0, true); return r.data; }),
  post: (p, b, ms) => request("POST", p, b, ms).then((r) => r.data), // ms：最多等多久（後端醒來要 30～60 秒）
  put: (p, b) => request("PUT", p, b).then((r) => r.data),
  del: (p) => request("DELETE", p).then((r) => r.data),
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
  return Number(s) === 0 ? `${(0).toFixed(digits)}%` : `${x > 0 ? "+" : ""}${s.replace("-", "−")}%`;
};
// 漲跌顏色：0 不上色
export const sign = (x, digits = 1) => (x == null || Number((x * 100).toFixed(digits)) === 0 ? "zero" : x > 0 ? "pos" : "neg");
export const money = (x) => (x == null ? "—" : Math.round(x).toLocaleString("zh-TW").replace("-", "−"));
export const price = (x) => (x == null ? "—" : Number(x).toLocaleString("zh-TW", { maximumFractionDigits: 2 }));
