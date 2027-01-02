import { S } from "./components/market/fmt.js";

// 個股頁的漲跌：股價先進資料庫，選股表最後才重算。選股表還是前一天的時候，拿它的漲跌配今天的股價會連正負號都錯，
// 這時改用這一頁自己的還原收盤價算；量比（今天是均量的幾倍）沒得算就空著；其他數字（RS、法人等）照舊，頁面上寫是哪一天的。
// 選股表比較新也一樣（冷門股、停牌：股價停在最後成交那天，選股表那天寫 0.00%）：日期不同就自己算。
export const metricsOld = (D) => !!D?.screener_date && !!D.date && String(D.screener_date) < String(D.date);
export function metricsNow(D) {
  const m = D?.metrics || {};
  if (!D?.metrics || !D.screener_date || !D.date || String(D.screener_date) === String(D.date)) return m;
  const c = D.bars.map((b) => b.c), last = c.at(-1);
  const ret = (k) => (c.length > k && c.at(-1 - k) ? (last / c.at(-1 - k) - 1) * 100 : null);
  return { ...m, r1: ret(1), r5: ret(5), r20: ret(20), r60: ret(60), r120: ret(120), vr: null };
}
// 報酬四格：格子窄，100% 以上不寫小數
export const retText = (v) => (v == null ? "—" : `${S(v, Math.abs(v) >= 100 ? 0 : 1)}%`);
