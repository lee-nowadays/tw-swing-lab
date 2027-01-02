// 「記一筆」用到的字和小算法（不碰畫面、不連網站）：每一種事問什麼、之前 → 之後怎麼寫、最近記的怎麼排。
import { money, price, sign } from "./api.js";
import { shortDay } from "./dates.js";
import { amounts, isUs, missingReason, moneyIn, roundIn, sharesText, signedIn, signedMoney, stopHit, tradePnl } from "./holdings.js";
import { KIND_NAME, dayOf } from "./ledger.js";
import { splitText } from "./look.js";
import { addDays } from "./when.js";

// 每一種要記的事：按鈕上的字、問哪一檔、欄位標題
export const ASK = {
  buy: { name: "買進", which: "選擇買進的股票", shares: "買進股數", price: "成交價" },
  sell: { name: "賣出", which: "選擇賣出的股票", shares: "賣出股數", price: "成交價" },
  match: { name: "調整股數、均價", which: "選擇要調整的股票", shares: "券商庫存股數", price: "券商均價" },
  cash_dividend: { name: "現金股利", which: "選擇配發股利的股票", amount: "現金股利總額" },
  have: { name: "新增原有持股", which: "選擇持有的股票", shares: "目前股數", price: "均價" },
  stock_dividend: { name: "股票股利", pick: "股票股利", which: "選擇配發股利的股票", shares: "配發股數" },
  split: { name: "股票分割", which: "選擇分割的股票", shares: "分割後總股數" },
  transfer_in: { name: "匯入", pick: "從其他券商匯入", which: "選擇匯入的股票", shares: "匯入股數", price: "均價" },
};
export const MAIN = ["buy", "sell", "match", "cash_dividend"], OTHER = ["have", "stock_dividend", "split", "transfer_in"];
export const canNew = (kind) => ["have", "buy", "transfer_in"].includes(kind); // 這幾種可以是還沒登記過的股票
// 第一步列哪幾種：一檔都沒有時只列能登記新股票的；已經有的那檔不用再登記
export const kindsFor = (list, { none, held }) => list.filter((k) => (none ? canNew(k) : k !== "have" || !held));

export const unitOf = (id) => (isUs(id) ? "US$" : "NT$");
export const label = (s) => `${s.stock_id} ${s.name || ""}`.trim();
export const day = (d) => (d ? shortDay(d) : "未填日期");
export const costText = (s) => (s.cost == null ? "未填" : price(s.cost));
export const nowText = (s) => `目前 ${sharesText(s.shares)}、均價${s.cost == null ? "未填" : ` ${price(s.cost)}`}`;
export const same = (a, b) => a.shares === b.shares && a.cost === b.cost;
const lots = (n, id) => (!isUs(id) && n >= 1000 ? `${money(Math.floor(n / 1000))} 張${n % 1000 ? `又 ${n % 1000} 股` : ""}` : sharesText(n));

// 變動的那幾行。rows：{ name, from, to, tail, cls }（沒變就沒有 from）；notes：{ text, warn }
const row = (name, from, to, tail = "") => ({ name, from: from === to ? null : from, to, tail });
const only = (name, to, cls = "") => ({ name, from: null, to, tail: "", cls });
export const nowRows = (s) => (s.shares ? [only("股數", sharesText(s.shares)), only("均價", costText(s))] : []);
export const dividendRows = (id, a, b = a) => [row("累計現金股利", moneyIn(a.dividends, unitOf(id)), moneyIn(b.dividends, unitOf(id)))];
// a、b：{ shares, cost, dividends }；v：這次填的；sale：{ pnl, fees }
export function changes(kind, id, a, b, v, sale) {
  const m = unitOf(id), notes = [];
  if (kind === "cash_dividend") return { rows: dividendRows(id, a, b), notes };
  if (!a.shares) { // 新的一檔：張數、均價、一共花多少
    const rows = [only("股數", lots(b.shares, id))];
    if (b.cost == null) notes.push({ text: "均價可以之後再填" });
    else rows.push(only("均價", costText(b)), only("成本", moneyIn(b.shares * b.cost, m)));
    return { rows, notes };
  }
  const rows = [row("股數", money(a.shares), money(b.shares), " 股")];
  if (b.shares) rows.push(row("均價", costText(a), costText(b)));
  if (sale) {
    rows.push(sale.pnl == null ? only("損益", "無法計算（未填均價）") : only("損益", signedIn(sale.pnl, m), sign(roundIn(sale.pnl, m))));
    if (sale.fees) notes.push({ text: `已扣除手續費、證交稅 ${moneyIn(sale.fees, m)}` });
  }
  if (["buy", "transfer_in"].includes(kind)) {
    notes.push({ text: `本次 ${lots(v.shares, id)}${v.price != null ? `，共 ${moneyIn(v.shares * v.price, m)}` : "，均價可以之後再填"}` });
  }
  if (same(a, b)) notes.push(kind === "match" ? { text: "與目前相同" } : kind === "edit" ? { text: "目前股數、均價不變" } : { text: "之後已經調整過，目前股數、均價不變", warn: true });
  return { rows, notes };
}

export function doneText({ kind, stock, before, values: v }) {
  if (kind === "cash_dividend") return `現金股利 ${moneyIn(v.amount, unitOf(stock.stock_id))}`;
  if (kind === "match") return v.sold ? `已調整，賣出 ${sharesText(v.sold.shares)}` : "已調整";
  if (!before.shares) return "已新增";
  return kind === "split" ? `分割後 ${sharesText(v.shares)}` : `${ASK[kind].name} ${sharesText(v.shares)}`;
}

// 日期前面那幾顆。lastClose：這檔（或同一個市場）最近的收盤日。
// 「上一個交易日」要對得上最近一個平日才寫：資料沒更新、連假時不亂說，自己打日期
export function recentDays(today, lastClose) {
  const yesterday = addDays(today, -1);
  let weekday = yesterday;
  while ([0, 6].includes(new Date(`${weekday}T00:00:00Z`).getUTCDay())) weekday = addDays(weekday, -1);
  const known = dayOf(lastClose) === weekday;
  return [["今天", today], [known && weekday === yesterday ? "昨天・上一個交易日" : "昨天", yesterday],
    ...(known && weekday !== yesterday ? [["上一個交易日", weekday]] : [])];
}

// 均價那格下面的提示（使用者 12/25：填的是券商的均價，已含買進手續費）。買了、賣了填的是成交價，不能這樣說
export const AVG_HINT = "請填券商顯示的均價（已含買進手續費）";
export const avgHint = (kind, id) => (["have", "match", "transfer_in"].includes(kind) && !isUs(id) ? AVG_HINT : "");

// 要看一下的事：分割還沒登記、碰到自己設的停損價、均價沒填、沒有收盤價
export const NO_COST = "未填均價，無法計算損益";
export const stopText = (h) => `已達停損價 ${price(h.stop)}（收盤價\u00a0${price(h.close)}）`;
export const noClose = (h) => (missingReason(h) === "尚無收盤價" ? "尚無收盤價，更新後會自動顯示" : missingReason(h));
export function todos(h) {
  const out = [];
  if (h.split) out.push({ kind: "split", text: splitText(h) });
  if (stopHit(h)) out.push({ kind: "stop", text: stopText(h) });
  if (h.cost == null) out.push({ kind: "cost", text: NO_COST });
  if (h.close == null) out.push({ kind: "close", text: noClose(h) });
  return out;
}

// 明細和賣出排在一起，新的在上面。logs：{ 持倉 id: { entries, … } }
// 沒有明細的那檔，登記的數字就是一筆；賣出看賣出紀錄，明細裡的賣出不重複列
export function records(rows, logs, trades) {
  const list = rows.flatMap((h) => {
    if (!logs[h.id]) return []; // 明細還沒讀到
    const { entries } = logs[h.id], listed = new Set(entries.map((e) => e.trade_id));
    // 賣過、但沒寫在明細裡：登記的股數已經扣掉賣的，不能說原本就登記這麼多
    const rest = trades.some((t) => t.stock_id === h.stock_id && !listed.has(t.id) && dayOf(t.bought_on) === dayOf(h.bought_on));
    const all = entries.length ? entries.filter((e) => e.kind !== "sell")
      : [{ id: 0, kind: "first", date: h.bought_on, shares: h.shares, price: h.cost, after_shares: h.shares, after_cost: h.cost }];
    return all.map((e) => ({ ...e, key: `${h.id}-${e.id}`, h, name: KIND_NAME[e.kind], left: rest && ["first", "open"].includes(e.kind) }));
  });
  const sales = trades.map((t) => ({ key: `t${t.id}`, id: t.id, kind: "sell", name: KIND_NAME.sell, date: t.sold_on, t, h: rows.find((h) => h.stock_id === t.stock_id) || t }));
  return [...list, ...sales].sort((a, b) => dayOf(b.date).localeCompare(dayOf(a.date)) || b.id - a.id);
}

// 一檔裡「買來的那幾筆」：照券商明細的排法，一筆一列（使用者 12/27）。其他的（配息、賣出、改均價…）另外列。
// 每一筆的賺賠＝用現在的收盤價賣掉這一筆。之後賣過、分割、配股、照券商改過的，這一筆還剩幾股、一股多少錢都說不準，不算
const LOTS = ["buy", "open", "first", "transfer_in"], BREAKS = ["sell", "split", "stock_dividend", "match", "cost_adjust"];
export function lotRows(h, list, discount) {
  const mine = list.filter((x) => LOTS.includes(x.kind)), rest = list.filter((x) => !LOTS.includes(x.kind));
  // 只有一筆、後來賣掉一些：剩下的就是這一筆，均價不會因為賣出改變
  const lone = mine.length === 1 && !h.split && h.cost != null && rest.every((y) => ["sell", "cash_dividend"].includes(y.kind));
  const rows = mine.map((x) => {
    if (lone) {
      const a = amounts(h, discount), cut = Number(x.shares) !== Number(h.shares);
      return { x, name: cut || x.left ? "剩餘" : x.kind === "buy" ? "" : x.name, day: day(x.date), shares: money(h.shares), price: x.price == null ? "—" : price(x.price), pnl: a.pnl, ret: a.ret };
    }
    const later = rest.some((y) => BREAKS.includes(y.kind) && (["open", "first"].includes(x.kind) || dayOf(y.date) >= dayOf(x.date)));
    const price1 = x.price == null ? null : Number(x.price) + (x.kind === "buy" ? (Number(x.fee) || 0) / x.shares : 0);
    const a = later || h.split || price1 == null ? { pnl: null, ret: null } : amounts({ stock_id: h.stock_id, shares: x.shares, cost: price1, close: h.close }, discount);
    return { x, name: x.left ? "剩餘" : x.kind === "buy" ? "" : x.name, day: day(x.date), shares: money(x.shares), price: x.price == null ? "—" : price(x.price), pnl: a.pnl, ret: a.ret };
  });
  return { rows, rest };
}

// 紀錄的一行：右邊的數字、下面的小字。inStock＝在那一檔的面板裡
export function logLine(x, inStock = false) {
  const m = unitOf(x.h.stock_id);
  if (x.t) {
    return { lab: "損益", right: tradePnl(x.t), cls: x.t.pnl == null ? "" : sign(roundIn(x.t.pnl, m)),
      sub: `${day(x.date)}　${sharesText(x.t.shares)}　${x.t.cost == null ? "" : `均價 ${price(x.t.cost)}　`}成交價 ${price(x.t.price)}`, after: x.t.fees ? `手續費、證交稅 ${money(x.t.fees)}` : "" };
  }
  const plus = ["match", "first", "open"].includes(x.kind) ? "" : "+";
  const right = x.kind === "cash_dividend" ? moneyIn(x.amount, m) : x.kind === "cost_adjust" ? `均價 ${price(x.price)}` : `${x.left ? "剩 " : plus}${sharesText(x.shares)}`;
  const paid = x.kind === "buy" ? "成交價" : "均價";
  const sub = `${day(x.date)}${x.price != null && x.kind !== "cost_adjust" ? `　${paid} ${price(x.price)}`
    : x.price == null && ["first", "open", "transfer_in"].includes(x.kind) ? "　未填均價" : ""}`;
  return { lab: "", right, cls: "", sub, after: "" };
}

// 清單的一列
export function stockLine(h, discount) {
  const a = amounts(h, discount), m = unitOf(h.stock_id);
  return { ...a, m, pnlText: signedMoney(a.pnl, ""), valueText: moneyIn(a.value, m), costText: moneyIn(a.costAmt, m) };
}
