// 「記一筆」走到哪一步、打到一半的字、存檔和復原。放在頁面外面：換頁再回來還在，重新整理就沒了。
import { reactive } from "vue";
import { addEntry, addHolding, addPnl, delEntry, delHolding, matchTo, putMatch, recordSale, undoSale } from "./sell.js";
import { loadSettings, settings } from "./settings.js";
import { ASK } from "./record.js";
import { dayOf, sharesOn } from "./ledger.js";
import { moneyIn } from "./holdings.js";
import { todayTaipei } from "./when.js";

// step 1 發生什麼事、2 哪一檔、3 填數字；done 是剛記好的結果；added 是連續登記時上一檔的結果；
// twice 是「已經登記過，這次是加買還是照券商改」；note 是別的頁面帶數字過來時的一句話
const START = { step: 1, kind: null, stock: null, trail: [], q: "", twice: null, added: null, done: null, note: "" };
export const flow = reactive({ ...START });
export const start = (x = {}) => Object.assign(flow, START, { trail: [] }, x);

// 每一檔每一種事打到一半的，各收各的，記好或按取消才清
export const drafts = reactive({});
export const keyOf = (kind, code) => `${code}|${kind}`;
export function dropDrafts(code) { for (const k of Object.keys(drafts)) if (k.startsWith(`${code}|`)) delete drafts[k]; }
const NUMS = ["shares", "price", "amount"];
export const filled = (v) => !!v && NUMS.some((k) => v[k] != null && v[k] !== v.was?.[k]);
export const halfKind = (code) => Object.keys(ASK).find((k) => filled(drafts[keyOf(k, code)]));
let lastDay; // 連續登記：同一天買的不用再打日期
export function draft(kind, stock, h) {
  const key = keyOf(kind, stock.stock_id);
  drafts[key] ||= { shares: null, price: null, amount: null, why: null, soldPrice: null, soldDate: todayTaipei(),
    date: kind === "have" && lastDay !== undefined ? lastDay : todayTaipei() };
  const v = drafts[key]; // 要從 drafts 拿：剛放進去的那個物件自己不會跟著畫面動
  // 照券商改：先帶現在的數字；沒改過的欄位跟著持倉更新
  if (kind === "match" && h) {
    const was = { shares: h.shares, price: h.cost ?? null, date: h.bought_on ? dayOf(h.bought_on) : null };
    for (const k of Object.keys(was)) if (!v.was || v[k] === v.was[k]) v[k] = was[k];
    v.was = was;
  }
  return v;
}
// 換成別種事（已經登記過的那檔要加買或照券商改）：填好的數字帶過去
export function carry(from, to, stock, h) {
  const old = drafts[keyOf(from, stock.stock_id)];
  if (!filled(old)) return;
  const v = draft(to, stock, h);
  for (const k of ["shares", "price"]) if (old[k] != null) v[k] = old[k];
  if (to !== "match" && old.date) v.date = old.date;
  delete drafts[keyOf(from, stock.stock_id)];
}

// 真的記下去。回傳 { id, undo, sale }：動到哪一列、怎麼倒回來、賣出的結果
export async function write(book, { kind, stock, h, v }) {
  if (!h) {
    const r = await addHolding({ stock_id: stock.stock_id, shares: v.shares, cost: v.price, bought_on: v.date });
    if (r.taken) return r;
    lastDay = v.date;
    return { id: r.id, undo: () => delHolding(r.id) };
  }
  const entries = book.logs[h.id].entries, had = new Set(entries.map((e) => e.id));
  const sell = async (s) => {
    const r = await recordSale({ holdingId: h.id, stockId: h.stock_id, shares: s.shares, price: s.price, soldOn: s.date, held: h.shares });
    await book.loadTrades();
    const trade = book.trades.value.filter((t) => t.stock_id === h.stock_id && t.shares === s.shares && t.price === s.price && dayOf(t.sold_on) === s.date)
      .sort((a, b) => b.id - a.id)[0];
    return { left: r.left, sale: { pnl: r.pnl, market: r.market, fees: trade?.fees || 0, trade }, undo: trade && (() => undoSale(trade)) };
  };
  if (kind === "sell") return { id: h.id, ...(await sell(v)) };
  if (kind === "match") {
    const s = v.sold && (await sell(v.sold)), bought_on = h.bought_on ? dayOf(h.bought_on) : null;
    const was = { ...h, bought_on, shares: s ? s.left : h.shares };
    if (s && s.left === v.shares && v.price === h.cost && (entries.length || v.date === bought_on)) return { id: h.id, ...s }; // 賣掉的扣完就和券商一樣了
    let r;
    try {
      r = await matchTo(was, { shares: v.shares, cost: v.price, ...(entries.length ? {} : { bought_on: v.date }) });
    } catch (e) {
      if (s) throw Object.assign(new Error(`賣出記好了，均價還沒改。${e.message}`), { half: true });
      throw e;
    }
    const added = r.entries.find((e) => !had.has(e.id) && !["open", "sell"].includes(e.kind));
    // 沒有多一筆的（直接改的，或今天已經改過一次）就再改成原本的數字
    const undo = () => (added ? delEntry(h.id, added.id) : putMatch(h.id, { shares: was.shares, cost: was.cost ?? null, ...(entries.length ? {} : { bought_on }) }));
    return { id: h.id, sale: s?.sale, undo: s ? s.undo && (async () => { await undo(); await s.undo(); }) : undo };
  }
  const body = { kind, date: v.date, shares: v.shares ?? null, price: v.price ?? null, amount: v.amount ?? null };
  if (kind === "split") body.shares -= sharesOn(h, entries, v.date); // 存的是多出來的
  const { added } = await addEntry(h.id, body, had);
  return { id: h.id, undo: added && (() => delEntry(h.id, added.id)) };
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
  return c > 0 ? { from: c, to: Math.round(c + (undo ? -pnl : pnl)) } : null;
}
// 回傳 { ok, text }；ok 是 false＝沒有改，可以再按一次
export async function changeCapital(market, d) {
  const r = await addPnl(market, d), name = capName(market);
  if (r === null) return { ok: false, text: `本金沒有改：${settings.error}` };
  const now = moneyIn(settings[market === "us" ? "capital_us" : "capital"], capUnit(market));
  return { ok: true, text: r ? `${name}改成 ${now}` : `${name}改成 ${now}，還沒存到網站上，等一下會自動再存` };
}
// 賣出刪掉之後要不要把本金改回來：算進過的問要不要改回來，沒算過的不問，不知道的先問有沒有。回傳 null 或問題
export async function capitalBack(t) {
  const known = inCapital[t.id], market = t.market === "us" ? "us" : "tw", m = capUnit(market);
  const offer = known === false ? null : await capitalOffer({ pnl: t.pnl, market }, true);
  if (!offer) return null;
  const won = t.pnl > 0, what = `這筆${won ? "賺" : "賠"}的 ${moneyIn(Math.abs(t.pnl), m)}，`, back = won ? "扣回來" : "加回來";
  return { market, change: -t.pnl, title: "本金", yes: known ? back : `有，${back}`, no: known ? "不用" : "沒有",
    text: `${what}${known ? `已經算進本金，要${back}嗎？` : `之前有${won ? "加進本金" : "從本金扣掉"}嗎？`}\n${moneyIn(offer.from, m)} → ${moneyIn(offer.to, m)}` };
}
