// 先在這裡算「記下去會變成多少」給人看，不存。算法和後端同一套（web/ledger.py derive、api.py 的賣出和對帳），
// 兩邊用同一份例子測（tests/fixtures/ledger-cases.json）。真的數字以後端存好回來的為準。
import { fee } from "./fees.js";
import { isUs, sellCost, sharesText } from "./holdings.js";

export const KIND_NAME = { first: "原本就有", open: "原本就有", buy: "買進", transfer_in: "轉入", cost_adjust: "改均價", match: "照券商改",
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

// 「買了」填的是成交價：補上估的買進手續費，均價才和券商 App 的同一種（api.py with_buy_fee）。賣出就只扣賣出那邊的（sellCost）
const withFee = (e, id, discount) => (e.kind !== "buy" || e.fee != null || isUs(id) || !e.shares || !e.price ? e : { ...e, fee: fee(e.shares * e.price, e.shares, discount) });
const edited = (e, body, id, discount) => { // 股數或價錢變了，手續費才重估；只改日期的照原本存的（api.py edited）
  const x = { ...e, fee: null, ...body };
  return x.fee == null && x.shares === e.shares && x.price === e.price ? { ...x, fee: e.fee ?? null } : withFee(x, id, discount);
};

// ── 和分割的先後順序：和後端 web/split_order.py 同一套，說明看那邊；兩邊跑同一份例子（tests/fixtures/split-order-cases.json）──
const md = (d) => d.replaceAll("-", "/"), KNOWN = ["match", "cost_adjust"];
const later = (a, b) => (dayOf(a.date).localeCompare(dayOf(b.date)) || a.id - b.id) > 0;
const heldBefore = (rows, s) => { try { return derive(rows.filter((x) => x.kind === "open" || dayOf(x.date) < dayOf(s.date))).shares; } catch { return null; } };
const soldText = (split, sold) => `${md(sold)} 的賣出比分割先記，賺賠是用分割前的均價算的。先到賣出紀錄刪掉那筆，記好 ${md(split)} 的分割，再記賣出`;
function problems(rows) {
  const out = {}, known = rows.filter((x) => KNOWN.includes(x.kind));
  for (const s of rows.filter((x) => x.kind === "split")) {
    const d = dayOf(s.date);
    for (const x of rows.filter((y) => y.id < s.id)) {
      const on = dayOf(x.date), key = `${x.id}-${s.id}`;
      if (x.kind === "split" && on === d) out[key] = `${md(d)} 已經記過分割了`;
      else if (x.kind === "split" && on > d && !known.some((k) => later(k, s) && later(x, k))) out[key] = `${md(on)} 已經記過另一次分割。先刪掉那筆，照日期先記 ${md(d)} 的，再記 ${md(on)} 的`;
      else if (KNOWN.includes(x.kind) && on === d) out[key] = `${md(d)} 已經照券商改過，那就是分割後的數字，不用再記分割。股數或均價不對，再照券商改一次`;
      else if (x.kind === "sell" && on >= d && !known.some((k) => dayOf(k.date) >= d && later(x, k))) out[key] = soldText(d, on);
    }
  }
  return out;
}
// 回傳 { rows, scaled }：scaled＝跟著重算的分割是哪幾天
function ordered(old, entries) {
  const had = problems(old), rows = entries.map((x) => ({ ...x })), scaled = [];
  for (const [k, text] of Object.entries(problems(rows))) need(k in had, text);
  for (const s of rows.filter((x) => x.kind === "split").sort((a, b) => (later(a, b) ? 1 : -1))) {
    const o = old.find((x) => x.id === s.id);
    if (!o || dayOf(o.date) !== dayOf(s.date) || o.shares !== s.shares) continue; // 這次就是在改這筆分割：照填的
    const a = heldBefore(old, o), b = heldBefore(rows, s);
    if (a == null || b == null || a === b) continue;
    if (a > 0 && b > 0 && (a + o.shares) % a === 0) { s.shares = b * (o.shares / a); scaled.push(dayOf(s.date)); }
    else need(rows.some((x) => x.kind === "match" && later(x, s)), `這筆在 ${md(dayOf(s.date))} 的分割之前，會變成幾股算不準。先刪掉那筆分割，記好這筆，再把分割記回來`);
  }
  return { rows, scaled };
}
export const scaledText = (days) => `${days.map(md).join("、")} 的分割也照著重算了`;
// 分割還沒登記就要記賣出（h.split 是後端比對的，web/splits.py）
const splitFirst = (h, date) => {
  const s = h.split;
  need(!s || dayOf(date) < s.date, s && `${md(s.date)} 的${s.up ? "分割" : "分割或減資"}還沒登記。先${s.up ? "記「分割」" : "「照券商改」"}，再記賣出，均價和賺賠才會對`);
};

const NEW = Number.MAX_SAFE_INTEGER; // 還沒存的那筆：同一天的排最後
const withRows = (h, entries, old) => {
  const { rows, scaled } = ordered(old, entries), r = derive(rows);
  need(r.shares > 0, "這樣算出來沒有股數了；全部賣掉請記「賣了」");
  return { h: { ...h, shares: r.shares, cost: round4(r.cost) }, entries: r.rows, dividends: r.dividends, scaled };
};

function leftAfter(entries, date, shares) {
  try { return derive([...entries, { id: NEW, kind: "sell", date, shares }]).shares > 0; } catch { return false; }
}

// 做一件事之後會變成怎樣。was＝{ h, entries }（h 是 null＝新的一檔）；
// act＝{ kind, shares, price, amount, date }，改一筆是 { kind: "edit", id, body }，刪一筆是 { kind: "drop", id }。
// 回傳 { h, entries, dividends, sale }；賣光時 h 是 null。記不進去就丟錯，訊息可以直接給人看
export function after({ h, entries = [] }, act, { discount = 0.6, today }) {
  const { kind, shares, price = null, amount = null, date } = act;
  if (!h) {
    const cost = withFee({ kind, shares, price }, act.stock_id, discount).fee;
    return { h: { shares, cost: cost == null ? price : round4(price + cost / shares), bought_on: date }, entries: [], dividends: 0 };
  }
  if (kind === "edit") return withRows(h, entries.map((e) => (e.id === act.id ? edited(e, act.body, h.stock_id, discount) : e)), entries);
  if (kind === "drop") return withRows(h, entries.filter((e) => e.id !== act.id), entries);
  if (kind === "sell") {
    need(shares <= h.shares, `最多只有 ${sharesText(h.shares)}`);
    splitFirst(h, date);
    const left = h.shares - shares;
    // 剛好等於現在的股數、日期卻在照券商改之前：現在的數字已經是賣完剩下的，不是賣光（api.py matched_after）
    const early = entries.some((e) => e.kind === "split" && dayOf(e.date) > date); // 日期在分割之前，股數卻剛好是分割後的：不是賣光
    const all = !left && !early && !leftAfter(entries, date, shares);
    let cost = h.cost;
    if (!all && entries.length) { // 賣的那天的均價：之後才加買、調整的不算
      const then = derive(entries.filter((e) => e.kind === "open" || dayOf(e.date) <= date));
      need(shares <= then.shares, `${date.replaceAll("-", "/")} 那天只有 ${sharesText(then.shares)}，日期或股數再看一下`);
      if (then.cost != null) cost = round4(then.cost);
    }
    const fees = sellCost(h.stock_id, shares, price, discount);
    const sale = { fees, pnl: cost ? (price - cost) * shares - fees : null, market: isUs(h.stock_id) ? "us" : "tw" };
    if (all) return { h: null, entries: [], dividends: 0, sale };
    if (!entries.length) return { h: { ...h, shares: left }, entries, dividends: 0, sale };
    return { ...withRows(h, [...entries, { id: NEW, kind, date, shares, price }], entries), sale };
  }
  if (kind === "match") {
    if (!entries.length) return { h: { ...h, shares, cost: price, bought_on: date === undefined ? h.bought_on : date }, entries, dividends: 0 };
    need(price != null, "這一檔有明細，均價要填");
    const now = derive(entries), last = now.rows.at(-1), day = [today, dayOf(last.date)].sort().at(-1);
    if (now.shares === shares && now.cost_known && round4(now.cost) === round4(price)) return withRows(h, entries, entries);
    // 今天已經改過一次就改那一筆
    const again = ["cost_adjust", "match"].includes(last.kind) && dayOf(last.date) === day;
    return withRows(h, [...(again ? entries.filter((e) => e.id !== last.id) : entries), { id: NEW, kind, date: day, shares, price }], entries);
  }
  const base = entries.length ? entries : [{ id: 0, kind: "open", date: [dayOf(h.bought_on) || date, date].sort()[0], shares: h.shares, price: h.cost }];
  return withRows(h, [...base, withFee({ id: NEW, kind, date, shares, price, amount }, h.stock_id, discount)], entries);
}

// 分割那天之前有幾股（之後才買的不算）
export const sharesOn = (h, entries, date) => (entries.length
  ? derive(entries.filter((e) => e.kind === "open" || dayOf(e.date) <= date)).shares : h.shares);
