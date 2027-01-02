// 資產頁填的現金、信貸、風險線：資產頁、今天頁、紅點共用一份。
// 網址帶 t：這些金額不留在手機的離線存檔裡（sw.js 看到 t 就不存），也不存 localStorage。
import { reactive } from "vue";
import { api, live, onFresh, onTrade } from "./api.js";
import { todayTaipei } from "./when.js";
import { dayRow, lateText } from "./wealthlog.js";
import { wealth } from "./wealth.js";

let promise = null;
onFresh(() => { promise = null; });
export const moneyRev = reactive({ n: 0 }); // 存好一次加一，紅點跟著重算
onTrade(() => { promise = null; moneyRev.n += 1; }); // 剛記過買賣：現金要不要跟著改，重問一次
export function getMoney(fresh = false) {
  if (fresh || !promise) promise = api.getNow(`/money?t=${Date.now()}`).catch((e) => { promise = null; throw e; });
  return promise;
}
// change(現在的) → 要存的 { cash, loans, budget, lines }。版本不對（別台剛改過）會丟錯，重讀之後讓人再改一次
export async function saveMoney(now, change) {
  const body = { cash: now.cash, loans: now.loans, budget: now.budget ?? null, lines: now.lines, ...change, rev: now.rev };
  try { return { ...now, ...(await api.put("/money", body)) }; }
  finally { promise = null; moneyRev.n += 1; }
}

// 淨資產的變化：打開網站時順手記今天的總數（同樣的數字不重送；rev 舊了＝別的地方或用講的剛改過，後端不收）。畫面上是上次存的舊數字、或股價停在前幾天（today＝/api/today）時不記；記不到就算了，下次打開再記
let sent = "", sending = null;
export function noteDay(holdings, data, today = null) {
  if (live.waking || live.savedAt || !data || !holdings) return Promise.resolve();
  const day = todayTaipei(), { row } = dayRow(wealth(holdings, data), data, day, lateText(holdings, today)), key = row && day + data.rev + JSON.stringify(row);
  if (!row || key === sent) return sending || Promise.resolve();
  sent = key;
  sending = api.put("/money/log", { ...row, rev: data.rev }).catch(() => { sent = ""; });
  return sending;
}
export const getLog = () => api.getNow(`/money/log?t=${Date.now()}`).then((x) => x.days);
export const dropDay = (day) => api.del(`/money/log/${day}`).then((x) => x.days);
// 「現金改好了」：記過的買賣不用再問。upto 是畫面上看到的那幾筆，中間又記的會再問
export async function settleCash(ask) {
  try { return await api.post("/money/settled", { upto: ask.upto }); }
  finally { promise = null; moneyRev.n += 1; }
}
