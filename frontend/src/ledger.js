// 先在這裡算「記下去會變成多少」給人看，不存。算法和後端同一套（web/ledger.py derive、api.py 的賣出和對帳），
// 兩邊用同一份例子測（tests/fixtures/ledger-cases.json）。真的數字以後端存好回來的為準。
import { FEE_RATE, MIN_FEE_LOT, MIN_FEE_ODD, taxRate } from "./fees.js";
import { isUs, sharesText } from "./holdings.js";

export const KIND_NAME = { first: "登記", open: "原本登記", buy: "買進", transfer_in: "轉入", cost_adjust: "改均價", match: "照券商改",
  stock_dividend: "配股", split: "分割", cash_dividend: "配息", sell: "賣出" };
const PRICED = ["open", "buy", "transfer_in"];
const ADDS = [...PRICED, "stock_dividend", "split"];
const need = (ok, text) => { if (!ok) throw new Error(text); };
export const dayOf = (d) => String(d || "").slice(0, 10);
const round4 = (x) => (x == null ? null : Math.round(x * 1e4) / 1e4);

// 照日期（同一天照輸入順序）算出股數、均價、累計配息；原本登記的一律最前面。rows 每筆加上算完當下的股數和均價
export function derive(entries) {
  let shares = 0, total = 0, known = true, dividends = 0;
  const order = (a, b) => (a.kind !== "open") - (b.kind !== "open") || dayOf(a.date).localeCompare(dayOf(b.date)) || a.id - b.id;
  const rows = [...entries].sort(order).map((e) => {
    const n = Number(e.shares) || 0, name = KIND_NAME[e.kind];
    if (ADDS.includes(e.kind)) {
      need(n > 0, `${name}的股數要大於 0`);
      if (PRICED.includes(e.kind)) {
        if (e.price == null) known = false; else total += n * e.price + (e.kind === "buy" ? Number(e.fee) || 0 : 0);
      }
      shares += n;
    } else if (e.kind === "sell") {
      need(n > 0 && n <= shares, `賣出的股數要在 1 到 ${shares} 之間`);
      total -= (total / shares) * n;
      shares -= n;
    } else if (e.kind === "cost_adjust") {
      need(e.price != null, "均價要填");
      need(shares > 0, "還沒有股數，不能改均價");
      total = shares * e.price; known = true;
    } else if (e.kind === "match") {
      need(n > 0 && e.price != null, "股數和均價要填");
      shares = n; total = n * e.price; known = true;
    } else if (e.kind === "cash_dividend") dividends += Number(e.amount) || 0;
    return { ...e, after_shares: shares, after_cost: shares && known ? total / shares : null };
  });
  return { shares, cost: shares && known ? total / shares : null, cost_known: known, dividends, rows };
}

// 一筆台股買進加賣出的手續費和稅；美股不算
function tradeFees(id, shares, cost, px, discount) {
  if (isUs(id)) return 0;
  const fee = (v) => Math.max(shares >= 1000 ? MIN_FEE_LOT : MIN_FEE_ODD, v * FEE_RATE * discount);
  return (cost ? fee(cost * shares) : 0) + fee(px * shares) + px * shares * taxRate(id);
}

const NEW = Number.MAX_SAFE_INTEGER; // 還沒存的那筆：同一天的排最後
const withRows = (h, entries) => {
  const r = derive(entries);
  need(r.shares > 0, "這樣算出來沒有股數了；全部賣掉請記「賣了」");
  return { h: { ...h, shares: r.shares, cost: round4(r.cost) }, entries: r.rows, dividends: r.dividends };
};

function leftAfter(entries, date, shares) {
  try { return derive([...entries, { id: NEW, kind: "sell", date, shares }]).shares > 0; } catch { return false; }
}

// 做一件事之後會變成怎樣。was＝{ h, entries }（h 是 null＝新的一檔）；
// act＝{ kind, shares, price, amount, date }，改一筆是 { kind: "edit", id, body }，刪一筆是 { kind: "drop", id }。
// 回傳 { h, entries, dividends, sale }；賣光時 h 是 null。記不進去就丟錯，訊息可以直接給人看
export function after({ h, entries = [] }, act, { discount = 0.6, today }) {
  const { kind, shares, price = null, amount = null, date } = act;
  if (!h) return { h: { shares, cost: price, bought_on: date }, entries: [], dividends: 0 };
  if (kind === "edit") return withRows(h, entries.map((e) => (e.id === act.id ? { ...e, ...act.body } : e)));
  if (kind === "drop") return withRows(h, entries.filter((e) => e.id !== act.id));
  if (kind === "sell") {
    need(shares <= h.shares, `最多只有 ${sharesText(h.shares)}`);
    const left = h.shares - shares;
    // 剛好等於現在的股數、日期卻在照券商改之前：現在的數字已經是賣完剩下的，不是賣光（api.py matched_after）
    const all = !left && !leftAfter(entries, date, shares);
    let cost = h.cost;
    if (!all && entries.length) { // 賣的那天的均價：之後才加買、調整的不算
      const then = derive(entries.filter((e) => e.kind === "open" || dayOf(e.date) <= date));
      need(shares <= then.shares, `${date.replaceAll("-", "/")} 那天只有 ${sharesText(then.shares)}，日期或股數再看一下`);
      if (then.cost != null) cost = round4(then.cost);
    }
    const fees = tradeFees(h.stock_id, shares, cost, price, discount);
    const sale = { fees, pnl: cost ? (price - cost) * shares - fees : null, market: isUs(h.stock_id) ? "us" : "tw" };
    if (all) return { h: null, entries: [], dividends: 0, sale };
    if (!entries.length) return { h: { ...h, shares: left }, entries, dividends: 0, sale };
    return { ...withRows(h, [...entries, { id: NEW, kind, date, shares, price }]), sale };
  }
  if (kind === "match") {
    if (!entries.length) return { h: { ...h, shares, cost: price, bought_on: date === undefined ? h.bought_on : date }, entries, dividends: 0 };
    need(price != null, "這一檔有明細，均價要填");
    const now = derive(entries), last = now.rows.at(-1), day = [today, dayOf(last.date)].sort().at(-1);
    if (now.shares === shares && now.cost_known && round4(now.cost) === round4(price)) return withRows(h, entries);
    // 今天已經改過一次就改那一筆
    const again = ["cost_adjust", "match"].includes(last.kind) && dayOf(last.date) === day;
    return withRows(h, [...(again ? entries.filter((e) => e.id !== last.id) : entries), { id: NEW, kind, date: day, shares, price }]);
  }
  const base = entries.length ? entries : [{ id: 0, kind: "open", date: [dayOf(h.bought_on) || date, date].sort()[0], shares: h.shares, price: h.cost }];
  return withRows(h, [...base, { id: NEW, kind, date, shares, price, amount }]);
}

// 分割那天之前有幾股（之後才買的不算）
export const sharesOn = (h, entries, date) => (entries.length
  ? derive(entries.filter((e) => e.kind === "open" || dayOf(e.date) <= date)).shares : h.shares);
