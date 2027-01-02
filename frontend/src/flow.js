// 「記一筆」走到哪一步、打到一半的字、存檔和復原。放在頁面外面：換頁再回來還在，重新整理就沒了。
import { reactive } from "vue";
import { addEntry, addHolding, addPnl, delEntry, delHolding, findSale, matchTo, recordSale, saleIds, stillSame, undoMatch, undoSale } from "./sell.js";
import { loadSettings, settings } from "./settings.js";
import { ASK } from "./record.js";
import { dayOf, sharesOn } from "./ledger.js";
import { moneyIn } from "./holdings.js";
import { todayTaipei } from "./when.js";

// step 1 發生什麼事、2 哪一檔、3 填數字；done 是剛記好的結果；added 是連續登記時上一檔的結果，day 是上一檔填的日期；
// twice 是「已經登記過，這次是加買還是照券商改」；note 是別的頁面帶數字過來時的一句話；err 是沒存成功的原因
const START = { step: 1, kind: null, stock: null, trail: [], q: "", twice: null, added: null, day: undefined, done: null, note: "", err: "" };
// saving 也放在這裡：存到一半關掉面板、換頁再回來，不能讓人再按一次變兩份
export const flow = reactive({ ...START, saving: false });
export const start = (x = {}) => Object.assign(flow, START, { trail: [] }, x);

// 每一檔每一種事打到一半的，各收各的，記好或按取消才清
export const drafts = reactive({});
export const keyOf = (kind, stock) => `${stock.id ?? stock.stock_id}|${kind}`;
export function dropDrafts(stock) { for (const k of Object.keys(ASK)) delete drafts[keyOf(k, stock)]; delete drafts[keyOf("stop", stock)]; }
const NUMS = ["shares", "price", "amount"];
export const filled = (v) => !!v && NUMS.some((k) => v[k] != null && v[k] !== v.was?.[k]);
export const halfKind = (stock) => Object.keys(ASK).find((k) => filled(drafts[keyOf(k, stock)]));
export function draft(kind, stock, h) {
  const key = keyOf(kind, stock);
  drafts[key] ||= { shares: null, price: null, amount: null, why: null, soldPrice: null, soldDate: todayTaipei(),
    date: kind === "have" && flow.day !== undefined ? flow.day : todayTaipei() };
  const v = drafts[key]; // 要從 drafts 拿：剛放進去的那個物件自己不會跟著畫面動
  // 照券商改：先帶現在的數字；沒改過的欄位跟著持倉更新
  if (kind === "match" && h) {
    const was = { shares: h.shares, price: h.cost ?? null, date: h.bought_on ? dayOf(h.bought_on) : null };
    for (const k of Object.keys(was)) if (!v.was || v[k] === v.was[k]) v[k] = was[k];
    v.was = was;
  }
  return v;
}
// 打開表單：沒打過數字的重來，不然幾天前打開過的那個日期會跟著存進去
export function openDraft(kind, stock, h) {
  if (!filled(drafts[keyOf(kind, stock)])) delete drafts[keyOf(kind, stock)];
  return draft(kind, stock, h);
}
// 換成別種事（已經登記過的那檔要加買或照券商改）：填好的數字帶過去。stock 是原本填的那檔，h 是登記過的那一列
export function carry(from, to, stock, h) {
  const key = stock && keyOf(from, stock), old = drafts[key];
  if (!filled(old) || stock.stock_id !== h.stock_id || key === keyOf(to, h)) return;
  const v = openDraft(to, h, h);
  for (const k of ["shares", "price"]) if (old[k] != null) v[k] = old[k];
  if (to !== "match" && old.date) v.date = old.date;
  delete drafts[key];
}

// 真的記下去，再把畫面的數字換成新的。回傳 { id, undo, sale, fresh }：動到哪一列、怎麼倒回來、賣出的結果、新數字讀到了沒
export async function write(book, x) {
  const known = x.kind === "sell" || x.v.sold ? await saleIds() : null;
  const r = await send(book, x, known);
  if (r.taken) return r;
  if (r.log) book.takeLog(r.id, r.log);
  const fresh = await book.reload(r.log ? undefined : r.id), s = r.sale;
  if (s) {
    s.trade = findSale(book.trades.value, s.what, known || undefined);
    s.fees = s.trade?.fees || 0;
    if (!s.trade) r.undo = null; // 找不到那筆紀錄就不給復原
  }
  return { ...r, fresh };
}
async function send(book, { kind, stock, h, v }, known) {
  if (!h) {
    const r = await addHolding({ stock_id: stock.stock_id, shares: v.shares, cost: v.price, bought_on: v.date, bought: kind === "buy" });
    return r.taken ? r : { id: r.id, undo: () => delHolding(r.id) };
  }
  const { entries } = book.logs[h.id], had = new Set(entries.map((e) => e.id));
  const sell = async (s) => {
    const what = { stockId: h.stock_id, shares: s.shares, price: s.price, day: s.date };
    const r = await recordSale({ holdingId: h.id, stockId: h.stock_id, shares: s.shares, price: s.price, soldOn: s.date, known });
    const sale = { ...r, what };
    return { id: h.id, sale, undo: () => undoSale(sale.trade) };
  };
  if (kind === "sell") return sell(v);
  if (kind === "match") {
    if (v.sold) await stillSame(h); // 先看有沒有動過，再記賣出
    const s = v.sold && (await sell(v.sold)), bought_on = h.bought_on ? dayOf(h.bought_on) : null;
    const was = { ...h, bought_on, shares: s ? s.sale.left : h.shares }, dated = !entries.length && !s; // 沒有明細的才能順便改買進日期
    if (s && s.sale.left === v.shares && v.price === h.cost) return s; // 賣掉的扣完就和券商一樣了
    let r;
    try {
      r = await matchTo(was, { shares: v.shares, cost: v.price, ...(dated ? { bought_on: v.date } : {}) });
    } catch (e) {
      if (s) throw Object.assign(new Error(`賣出已儲存，均價尚未調整。${e.message}`), { half: true });
      throw e;
    }
    const added = r.entries.filter((e) => !had.has(e.id) && ["match", "cost_adjust"].includes(e.kind) && Math.abs(e.price - r.body.cost) < 1e-4).sort((a, b) => b.id - a.id)[0];
    let back = false; // 第二步沒復原成功、再按一次時，不要重做第一步
    const undo = async () => {
      // 沒有多一筆的（直接改的，或今天已經改過一次）就再改成原本的數字
      if (!back) await (added ? delEntry(h.id, added.id) : undoMatch(h.id, r.body, { shares: was.shares, cost: was.cost ?? null, ...(dated ? { bought_on } : {}) }));
      back = true;
      if (s) await s.undo();
    };
    return { id: h.id, log: r, sale: s?.sale, undo };
  }
  const body = { kind, date: v.date, shares: v.shares ?? null, price: v.price ?? null, amount: v.amount ?? null };
  if (kind === "split") { await stillSame(h); body.shares -= sharesOn(h, entries, v.date); } // 存的是多出來的
  const r = await addEntry(h.id, body, had);
  return { id: h.id, log: r, undo: r.added && (() => delEntry(h.id, r.added.id)) };
}

// ── 賺賠和本金：按了才改 ──────────────
const inCapital = {}; // 這次打開網站後記的賣出 → 賺賠有沒有算進本金
export const noteCapital = (trade, yes) => { if (trade) inCapital[trade.id] = yes; };
export const capName = (market) => (market === "us" ? "美股本金" : "台股本金");
export const capUnit = (market) => (market === "us" ? "US$" : "NT$");
// 問之前先重讀本金，問題裡寫的「從多少變成多少」才會是現在的。沒填本金、沒有賺賠就回 null，不用問
export async function capitalOffer({ pnl, market }, undo = false) {
  if (!pnl) return null;
  await loadSettings(true);
  const c = Number(settings[market === "us" ? "capital_us" : "capital"]);
  const to = Math.round(c + (undo ? -pnl : pnl));
  return c > 0 && to !== Math.round(c) ? { from: c, to } : null; // 不到一塊錢：本金一樣，不用問
}
export const TAKING = "本金更新中，請勿關閉…"; // 要先讀網站上最新的本金才改：這時關掉就沒改到
export const LATE = "，尚未同步到網站，稍後會自動重試";
// 回傳 { ok, late, text }；ok 是 false＝沒有改，可以再按一次；late＝改了但還沒存到網站上
export async function changeCapital(market, d) {
  const r = await addPnl(market, d), name = capName(market);
  if (r === null) return { ok: false, text: `本金未更新：${settings.error}` };
  const now = moneyIn(settings[market === "us" ? "capital_us" : "capital"], capUnit(market));
  return { ok: true, late: !r, text: `${name}已改為 ${now}` };
}
// 賣出刪掉之後要不要把本金改回來：算進過的問要不要改回來，沒算過的不問，不知道的先問有沒有。回傳 null 或問題
export async function capitalBack(t) {
  const known = inCapital[t.id], market = t.market === "us" ? "us" : "tw", m = capUnit(market);
  const offer = known === false ? null : await capitalOffer({ pnl: t.pnl, market }, true);
  if (!offer) return null;
  const won = t.pnl > 0, what = `這筆${won ? "獲利" : "虧損"} ${moneyIn(Math.abs(t.pnl), m)}，`, back = won ? "從本金扣除" : "加回本金";
  return { market, change: -t.pnl, title: "本金", yes: known ? back : `是，${back}`, no: known ? "不變更" : "否",
    text: `${what}${known ? `已計入本金，是否${back}？` : `之前是否已${won ? "計入本金" : "從本金扣除"}？`}\n${moneyIn(offer.from, m)} → ${moneyIn(offer.to, m)}` };
}
