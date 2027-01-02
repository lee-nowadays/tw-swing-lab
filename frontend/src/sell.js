// 「我賣了」：今天頁和持倉頁共用同一套：記賣出、記換檔賣得的錢、把賺賠算進本金、刪掉記錯的。
import { api, money } from "./api.js";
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
export const failText = (e, head = "存檔失敗") => (e.unsure ? e.message : `${head}：${e.message}`);
// 一定要最新的：網址每次不同，api.js 和 service worker 才不會拿上次存的那份來回
export const readNow = (path) => api.get(`${path}?t=${Date.now()}`);

// 買進一定要有價：沒填的話後端會拿原本的均價算全部的股數，賺賠會差很多
export const buyProblem = (entry, text = "成交價要填") => (entry.price == null ? text : "");

const rowOf = async (id) => (await readNow("/holdings")).find((h) => h.id === id);
const GONE = "這一檔已經不在你的持股裡了";
const entriesPath = (id) => `/holdings/${id}/entries`;

// 登記新的一檔。先看最新的清單：別的分頁、別台可能剛登記過，已經有就回 { taken } 不存，不要變兩列。存好回 { id }
// bought：是剛買的（不是把券商原本就有的登記進來）：資產頁要提醒現金可能沒改
export async function addHolding({ stock_id, shares, cost, bought_on, bought }) {
  const find = async () => (await readNow("/holdings")).find((h) => h.stock_id === stock_id);
  const taken = await find();
  if (taken) return { taken };
  return sendOnce(() => api.post("/holdings", { stock_id, shares, cost: cost ?? null, bought_on: bought_on || null, stop: null, note: "", ...(bought ? { bought: true } : {}) }), async () => {
    const h = await find();
    return h && h.shares === shares && { id: h.id };
  });
}

// 加一筆明細（買進、轉入、配股、分割、配息）。had：原本有哪幾筆的 id。回傳新的明細，多一個 added＝剛加的那筆
export async function addEntry(id, body, had) {
  const added = (r) => r.entries.find((e) => !had.has(e.id) && e.kind !== "open" && Object.keys(body).every((k) => (k === "date" ? String(e.date).slice(0, 10) : e[k] ?? null) === (body[k] ?? null)));
  const r = await sendOnce(() => api.post(entriesPath(id), body), async () => {
    const x = await readNow(entriesPath(id));
    return added(x) && x;
  });
  return { ...r, added: added(r) };
}

const movedTo = (n) => Object.assign(new Error(`股數剛在別的地方改成 ${money(n)} 股，請看一下再存`), { moved: true });
// 要照「現在幾股」算的（分割、少的是賣掉的）：存之前先看別台有沒有動過，動過就停下來
export async function stillSame(h) {
  const now = await rowOf(h.id);
  if (!now) throw new Error(GONE);
  if (now.shares !== h.shares) throw movedTo(now.shares);
}

// 改成和券商一樣。回傳 { entries, body }，body＝真的送出去的。was：畫面上原本的 { id, shares, cost, bought_on }；v：填的（bought_on 只有沒有明細的那檔才帶）。
// 畫面可能是舊的（別台剛加買）：沒動的那格用最新的；兩邊都動過股數就停下來，不然會蓋掉
export async function matchTo(was, v) {
  const now = await rowOf(was.id);
  if (!now) throw new Error(GONE);
  if (now.shares !== was.shares && v.shares !== was.shares && v.shares !== now.shares) {
    throw movedTo(now.shares);
  }
  const body = { shares: v.shares === was.shares ? now.shares : v.shares, cost: (v.cost ?? null) === (was.cost ?? null) ? now.cost ?? null : v.cost ?? null };
  if ("bought_on" in v) body.bought_on = v.bought_on === was.bought_on ? now.bought_on || null : v.bought_on;
  return { ...(await putMatch(was.id, body)), body };
}
// 倒回照券商改之前的數字：之後又在別的地方改過的就不動，不然會把那些一起蓋掉
export async function undoMatch(id, body, was) {
  const now = await rowOf(id);
  if (!now) throw new Error(GONE);
  if (now.shares !== body.shares || Math.abs((now.cost ?? -1) - (body.cost ?? -1)) > 1e-4) throw Object.assign(new Error("之後又在別的地方改過，請看一下再改"), { moved: true });
  return putMatch(id, was);
}
// 重按不會變兩份，但要分得出其實有沒有存到
export const putMatch = (id, body) => sendOnce(() => api.put(`/holdings/${id}/match`, body), async () => {
  const h = await rowOf(id);
  const sameDay = !("bought_on" in body) || (h?.bought_on || null) === (body.bought_on || null);
  return h && sameDay && h.shares === body.shares && Math.abs((h.cost ?? -1) - (body.cost ?? -1)) < 1e-4 && readNow(entriesPath(id));
});

// 賣之前已經有哪幾筆賣出紀錄（id）；讀不到就是 null。一定要剛讀的：拿畫面上舊的來比，別台剛記的一模一樣的會被當成這次的
export const saleIds = () => readNow("/trades").then((x) => new Set(x.map((t) => t.id)), () => null);

// 第七輪起網站不對 0050／00631L 出換檔、調回的單，賣出只記賺賠（不讀 settings.core_swap）
// known：送出之前的 saleIds()，每次都要給；null 或沒給＝回應丟掉時只能說不確定。回傳 { pnl, market, left }
export async function recordSale({ holdingId, stockId, shares, price, soldOn, known }) {
  const day = soldOn || todayTaipei();
  const r = await sendOnce(() => api.post(`/holdings/${holdingId}/sell`, { shares: Number(shares), price: Number(price), sold_on: day }), async () => {
    // 有沒有存到看賣出紀錄多了一筆沒有，不看股數：補記以前的賣出、後來又照券商改過的，股數不會變
    if (!known) throw new Error();
    const t = findSale(await readNow("/trades"), { stockId, shares, price, day }, known);
    return t && { left: (await rowOf(holdingId))?.shares ?? 0, pnl: t.pnl, market: t.market };
  });
  return { pnl: r.pnl, market: r.market === "us" ? "us" : "tw", left: r.left };
}
// 剛記的那筆賣出（比原本多出來的、最新的）
export const findSale = (trades, { stockId, shares, price, day }, known = new Set()) => trades
  .filter((t) => !known.has(t.id) && t.stock_id === stockId && t.shares === Number(shares) && t.price === Number(price) && String(t.sold_on).slice(0, 10) === day)
  .sort((a, b) => b.id - a.id)[0];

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
  if (r.lost) return { text: "刪好了，股數看持股頁。", ...done }; // 沒收到回應，不知道放回幾股
  const restored = "pnl" in r; // 舊版網站只回 {ok}，不會放回持倉
  const back = r.restored ?? t.shares; // 賣出之後又對過帳的，股數以對帳為準
  const text = restored ? (back ? `刪好了，${money(back)} 股放回持股。` : "刪好了。之後改過股數，持股不變。") : `刪好了。持股沒有自動加回去，要的話按「記一筆」登記補回 ${money(t.shares)} 股。`;
  return { text, ...done };
}

// 改、刪一筆明細（hid＝哪一檔；沒給手續費的網站會自己估，不拿來比），存停損價，移出：回應丟掉時一樣先重讀
export const putEntry = (hid, id, body) => sendOnce(() => api.put(`${entriesPath(hid)}/${id}`, body), async () => {
  const r = await readNow(entriesPath(hid));
  const e = r.entries.find((x) => x.id === id);
  return e && Object.keys(body).filter((k) => k !== "fee" || body.fee != null).every((k) => (k === "date" ? String(e.date).slice(0, 10) : e[k] ?? null) === (body[k] ?? null)) && r;
});
export const delEntry = (hid, id) => sendOnce(() => api.del(`${entriesPath(hid)}/${id}`), async () => {
  const r = await readNow(entriesPath(hid));
  return !r.entries.some((x) => x.id === id) && r;
});
// 股數、均價照剛重讀的那一列，只改停損價：畫面可能是幾天前的，一起存會把別台改的蓋回舊的
export async function putStop(id, stop) {
  const h = await rowOf(id);
  if (!h) throw new Error(GONE);
  return sendOnce(() => api.put(`/holdings/${id}`, { stock_id: h.stock_id, shares: h.shares, cost: h.cost ?? null,
    bought_on: h.bought_on || null, stop, note: h.note || "" }), async () => {
    const now = await rowOf(id);
    return now && (now.stop ?? null) === stop;
  });
}
export const delHolding = (id) => sendOnce(() => api.del(`/holdings/${id}`), async () => !(await readNow("/holdings")).some((x) => x.id === id));
