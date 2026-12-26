// 資產頁填的現金、信貸、風險線：資產頁、今天頁、紅點共用一份。
// 網址帶 t：這些金額不留在手機的離線存檔裡（sw.js 看到 t 就不存），也不存 localStorage。
import { reactive } from "vue";
import { api, onFresh, onTrade } from "./api.js";

let promise = null;
onFresh(() => { promise = null; });
export const moneyRev = reactive({ n: 0 }); // 存好一次加一，紅點跟著重算
onTrade(() => { promise = null; moneyRev.n += 1; }); // 剛記過買賣：現金要不要跟著改，重問一次
export function getMoney(fresh = false) {
  if (fresh || !promise) promise = api.getNow(`/money?t=${Date.now()}`).catch((e) => { promise = null; throw e; });
  return promise;
}
// change(現在的) → 要存的 { cash, loans, lines }。版本不對（別台剛改過）會丟錯，重讀之後讓人再改一次
export async function saveMoney(now, change) {
  const body = { cash: now.cash, loans: now.loans, lines: now.lines, ...change, rev: now.rev };
  try { return { ...now, ...(await api.put("/money", body)) }; }
  finally { promise = null; moneyRev.n += 1; }
}
// 「現金改好了」：記過的買賣不用再問。upto 是畫面上看到的那幾筆，中間又記的會再問
export async function settleCash(ask) {
  try { return await api.post("/money/settled", { upto: ask.upto }); }
  finally { promise = null; moneyRev.n += 1; }
}
