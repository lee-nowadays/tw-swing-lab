// 「我賣了」：今天頁和持倉頁共用同一套：記賣出、記換檔賣得的錢、把賺賠算進本金、刪掉記錯的。
import { api, money } from "./api.js";
import { moneyIn } from "./holdings.js";
import { loadSettings, saveNow, settings } from "./settings.js";
import { todayTaipei } from "./when.js";

// 存檔送出去之後失敗（502、斷線）：後端可能已經存好，只是回應丟掉，照著再按一次就變兩份。
// 所以先重讀一次再說話。check 回有值＝其實存好了；回空的＝真的沒存到；重讀也失敗就說不確定。
const UNSURE = "連不上網站，不確定有沒有存到。等一下重新整理，看現在的股數再決定要不要再按。";
export async function sendOnce(send, check) {
  try { return await send(); } catch (e) {
    if (e.status >= 400 && e.status < 500) throw e; // 網站有回話（例如「最多只有 500 股」）：照它說的講
    let got;
    try {
      await new Promise((ok) => setTimeout(ok, 600)); // 讓後端把那一筆寫完
      got = await check();
    } catch { throw Object.assign(new Error(UNSURE), { unsure: true }); }
    if (!got) throw e;
    return got;
  }
}
export const failText = (e, head = "沒存成功") => (e.unsure ? e.message : `${head}：${e.message}`);
// 一定要最新的：網址每次不同，api.js 和 service worker 才不會拿上次存的那份來回
export const readNow = (path) => api.get(`${path}?t=${Date.now()}`);

// 買進一定要有價：沒填的話後端會拿原本的均價算全部的股數，賺賠會差很多
export const buyProblem = (entry, text = "成交價要填") => (entry.price == null ? text : "");

// 改成 N 股：均價沒填就留網站上最新的（畫面可能是舊的，別台剛改過）
export async function matchShares(id, shares, cost) {
  const row = async () => (await readNow("/holdings")).find((h) => h.id === id);
  const now = await row();
  if (!now) throw new Error("這一檔已經不在持倉了");
  const body = { shares, cost: cost ?? now.cost ?? null };
  return sendOnce(() => api.put(`/holdings/${id}/match`, body), async () => {
    const h = await row();
    return h && h.shares === shares && Math.abs((h.cost ?? -1) - (body.cost ?? -1)) < 1e-4;
  });
}

// 第七輪起網站不對 0050／00631L 出換檔、調回的單，賣出只記賺賠（不讀 settings.core_swap）
// held：賣之前有幾股。回傳 { text, pnl, market, left }
export async function recordSale({ holdingId, stockId, shares, price, soldOn, held, oldCost = false }) {
  const day = soldOn || todayTaipei();
  // 賣出日期在對帳之前的，存好了股數也不會變：靠「多了一筆一樣的賣出紀錄」認，所以送之前先記下有哪幾筆
  const had = await readNow("/trades").then((x) => new Set(x.map((t) => t.id)), () => null);
  const r = await sendOnce(() => api.post(`/holdings/${holdingId}/sell`, { shares: Number(shares), price: Number(price), sold_on: day }), async () => {
    const left = (await readNow("/holdings")).find((h) => h.id === holdingId)?.shares ?? 0;
    const t = (await readNow("/trades")).find((x) => !had?.has(x.id) && x.stock_id === stockId && x.shares === Number(shares) && x.price === Number(price) && x.sold_on === day);
    if (left === held && !t) return null;
    if (left !== held - shares && !(had && t)) throw new Error(); // 別台也改過，或分不出那筆是不是剛才的：說不準
    return t && { left, pnl: t.pnl, market: t.market };
  });
  const us = r.market === "us";
  const unit = us ? "US$" : "NT$";
  let text = r.pnl == null ? "記好了" : `記好了：這筆${r.pnl >= 0 ? "賺" : "賠"} ${moneyIn(Math.abs(r.pnl), unit)}${us ? "" : "（已扣手續費和證交稅）"}`;
  if (oldCost && r.pnl != null) text += "。有轉入沒填均價，這個賺賠是用舊均價估的";
  if (r.left) text += `。還剩 ${money(r.left)} 股`;
  return { text, pnl: r.pnl, market: us ? "us" : "tw", left: r.left };
}

// 賺賠算進本金（使用者按「算進去」才改）。先重讀：另一台可能改過本金，加在畫面上那個舊的會把它蓋掉。
// true＝存到了（或沒填本金，不用改）；false＝改了但還沒存到網站上；null＝讀不到網站上的，沒有改
export async function addPnl(market, pnl) {
  if (!(await loadSettings(true))) return null;
  const key = market === "us" ? "capital_us" : "capital";
  const cap = Number(settings[key]);
  if (!(cap > 0 && pnl)) return true;
  settings[key] = Math.round(cap + pnl);
  return saveNow();
}

// 刪掉記錯的賣出紀錄：新版網站會把股數放回持倉（換檔賣了多少是看賣出紀錄算的，會跟著變）
export async function undoSale(t) {
  const r = await sendOnce(() => api.del(`/trades/${t.id}`), async () =>
    !(await readNow("/trades")).some((x) => x.id === t.id) && { lost: true });
  const done = { pnl: t.pnl, market: t.market === "us" ? "us" : "tw" };
  if (r.lost) return { text: "刪好了，股數看下面的持倉。", ...done }; // 沒收到回應，不知道放回幾股
  const restored = "pnl" in r; // 舊版網站只回 {ok}，不會放回持倉
  const back = r.restored ?? t.shares; // 賣出之後又對過帳的，股數以對帳為準
  const text = restored ? (back ? `刪好了，${money(back)} 股放回持倉。` : "刪好了。之後改過股數，持倉不變。") : `刪好了。持倉沒有自動加回去，要的話自己在上面「＋ 加入」補回 ${money(t.shares)} 股。`;
  return { text, ...done };
}

// 改、刪一筆明細（path＝這一檔的明細），存停損價，移出：回應丟掉時一樣先重讀
export const putEntry = (path, id, body) => sendOnce(() => api.put(`${path}/${id}`, body), async () => {
  const r = await readNow(path);
  const e = r.entries.find((x) => x.id === id);
  return e && Object.keys(body).every((k) => (k === "date" ? String(e.date).slice(0, 10) : e[k] ?? null) === (body[k] ?? null)) && r;
});
export const delEntry = (path, id) => sendOnce(() => api.del(`${path}/${id}`), async () => {
  const r = await readNow(path);
  return !r.entries.some((x) => x.id === id) && r;
});
// h：剛重讀的那一列（股數、均價照它的，只改停損價）
export const putStop = (h, stop) => sendOnce(() => api.put(`/holdings/${h.id}`, { stock_id: h.stock_id, shares: h.shares, cost: h.cost ?? null,
  bought_on: h.bought_on || null, stop, note: h.note || "" }), async () => {
  const now = (await readNow("/holdings")).find((x) => x.id === h.id);
  return now && (now.stop ?? null) === stop;
});
export const delHolding = (id) => sendOnce(() => api.del(`/holdings/${id}`), async () => !(await readNow("/holdings")).some((x) => x.id === id));
