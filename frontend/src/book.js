// 持倉頁的資料：每一檔、每一檔的明細、賣出紀錄。頁面和「記一筆」共用一份（provide "book"）。
import { computed, reactive, ref } from "vue";
import { api } from "./api.js";
import { todayTaipei } from "./when.js";
import { after } from "./ledger.js";
import { isUs } from "./holdings.js";
import { settings } from "./settings.js";

const NONE = { shares: 0, cost: null, dividends: 0, n: 0 };

export function useBook() {
  const raw = ref([]), trades = ref([]);
  const logs = reactive({}), logErrs = reactive({}); // 持倉 id → { entries, summary }、讀不到的原因
  const loading = ref(true), loaded = ref(false), error = ref(""), tradesErr = ref(false), settled = ref(false);

  // 有轉入沒填均價的就是還不知道均價：後端會給空的，手機上存過的舊資料可能還有舊均價，照明細拿掉
  const rows = computed(() => raw.value.map((h) => (logs[h.id]?.summary?.cost_known === false ? { ...h, cost: null } : h)));
  const row = (id) => rows.value.find((h) => h.id === id) || null;
  // stock 有 id 就認那一列（同一檔登記過兩列的舊資料），沒有就認代號
  const held = (stock) => (stock && (row(stock.id) || rows.value.find((h) => h.stock_id === stock.stock_id))) || null;
  // 一檔現在的樣子：股數、均價、累計配息、明細幾筆
  function snap(h) {
    if (!h) return { ...NONE };
    const log = logs[h.id];
    return { shares: h.shares, cost: h.cost ?? null, dividends: log?.summary?.dividends || 0, n: log?.entries.length || 0 };
  }
  const tryIt = (was, act) => after(was, act, { discount: settings.fee_discount, today: todayTaipei() });
  // 同一個市場最近的收盤日
  const lastClose = (id) => rows.value.filter((h) => isUs(h.stock_id) === isUs(id)).map((h) => String(h.close_date || "").slice(0, 10)).sort().at(-1) || "";

  const asked = {}; // 同一個連著讀兩次：只認後面那次，慢回來的舊數字不能蓋掉新的
  const turn = (k) => { const n = (asked[k] = (asked[k] || 0) + 1); return () => n === asked[k]; };
  async function loadRows() {
    const last = turn("rows");
    try { const r = await api.get("/holdings"); if (last()) { raw.value = r; loaded.value = true; error.value = ""; } } catch (e) { if (last()) error.value = e.message; }
    loading.value = false;
    return !error.value;
  }
  async function loadTrades() {
    const last = turn("trades");
    try { const r = await api.get("/trades"); if (last()) { trades.value = r; tradesErr.value = false; } } catch { if (last()) tradesErr.value = true; }
    return !tradesErr.value;
  }
  // 存好時網站會順便回傳明細：直接用，不用再讀一次
  function takeLog(id, r) { turn(id); logs[id] = { entries: r.entries, summary: r.summary }; delete logErrs[id]; }
  async function loadLog(id) {
    const last = turn(id);
    try { const r = await api.get(`/holdings/${id}/entries`); if (last()) takeLog(id, r); } catch (e) { if (last()) { delete logs[id]; logErrs[id] = e.message; } }
    return !logErrs[id];
  }
  const loadLogs = () => Promise.all(raw.value.filter((h) => !logs[h.id]).map((h) => loadLog(h.id)));
  // 持倉一到就先顯示，不等賣出紀錄和明細（後端剛醒時它們沒有上次存的可以先給）
  async function load() {
    if (!loaded.value) loading.value = true;
    const t = loadTrades();
    const ok = await loadRows();
    await Promise.all([t, loadLogs()]);
    settled.value = true;
    return ok;
  }
  // 改了東西之後：重讀持倉、賣出紀錄和動到的那檔的明細。別台剛改過股數的那幾檔也順便重讀
  async function reload(id) {
    const [a, b] = await Promise.all([loadRows(), loadTrades()]);
    const stale = raw.value.filter((h) => h.id === id || !logs[h.id] || (logs[h.id].summary && logs[h.id].summary.shares !== h.shares));
    const c = await Promise.all(stale.map((h) => loadLog(h.id)));
    return a && b && c.every(Boolean);
  }
  return { rows, trades, logs, logErrs, loading, loaded, error, tradesErr, settled, row, held, snap, tryIt, lastClose, load, loadLog, takeLog, reload };
}
