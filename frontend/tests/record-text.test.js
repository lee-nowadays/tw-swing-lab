// 「記一筆」的字：之前 → 之後、日期那幾顆、要看一下的事、最近記的怎麼排
import { test } from "node:test";
import assert from "node:assert/strict";
import * as R from "../src/record.js";

const at = (shares, cost, dividends = 0) => ({ shares, cost, dividends });
const show = (x) => [...x.rows.map((r) => `${r.name} ${r.from != null ? `${r.from} → ` : ""}${r.to}${r.tail}`), ...x.notes.map((n) => n.text)];

test("之前 → 之後：變的才寫箭頭", () => {
  assert.deepEqual(show(R.changes("buy", "0056", at(2000, 21.8), at(3000, 22.8), { shares: 1000, price: 24.8 })),
    ["股數 2,000 → 3,000 股", "均價 21.8 → 22.8", "本次 1 張，共 NT$24,800"]);
  assert.deepEqual(show(R.changes("sell", "0056", at(2000, 21.8), at(1000, 21.8), {}, { pnl: 3134.2, fees: 65.8 })),
    ["股數 2,000 → 1,000 股", "均價 21.8", "損益 +NT$3,134", "已扣除手續費、證交稅 NT$66"]);
  assert.deepEqual(show(R.changes("cash_dividend", "QQQ", at(1, 1, 1.2), at(1, 1, 1.66), {})), ["累計現金股利 US$1.20 → US$1.66"]);
});
test("新的一檔：張數、成本；均價沒填就說之後再補", () => {
  assert.deepEqual(show(R.changes("have", "0056", at(0, null), at(2500, 40), {})), ["股數 2 張又 500 股", "均價 40", "成本 NT$100,000"]);
  assert.deepEqual(show(R.changes("have", "QQQ", at(0, null), at(2500, null), {})), ["股數 2,500 股", "均價可以之後再填"]);
});
test("補記以前的、數字沒變：要講為什麼，不然像沒存到", () => {
  const x = R.changes("buy", "0056", at(2000, 21.8), at(2000, 21.8), { shares: 10, price: 5 });
  assert.deepEqual(x.notes.at(-1), { text: "之後已經調整過，目前股數、均價不變", warn: true });
  assert.equal(R.changes("match", "0056", at(1, 2), at(1, 2), {}).notes[0].text, "與目前相同");
});

test("日期那幾顆：上一個交易日對得上才寫", () => {
  assert.deepEqual(R.recentDays("2026-12-25", "2026-12-24"), [["今天", "2026-12-25"], ["昨天・上一個交易日", "2026-12-24"]]);
  assert.deepEqual(R.recentDays("2026-12-27", "2026-12-25"), [["今天", "2026-12-27"], ["昨天", "2026-12-26"], ["上一個交易日", "2026-12-25"]]); // 星期日
  assert.deepEqual(R.recentDays("2026-12-25", "2026-12-23").map((x) => x[0]), ["今天", "昨天"]); // 資料沒更新，不亂說
  assert.deepEqual(R.recentDays("2026-12-25", "").length, 2);
});

test("提醒：碰到停損價、均價沒填、無收盤價；不叫人賣", () => {
  const t = (h) => R.todos(h).map((x) => x.text.replace("\u00a0", " "));
  assert.deepEqual(t({ stock_id: "2454", name: "聯發科", cost: 1460, close: 1385, stop: 1400 }), ["已達停損價 1,400（收盤價 1,385）"]);
  assert.deepEqual(t({ stock_id: "00878", name: "國泰", cost: null, close: 25, stop: null }), ["未填均價，無法計算損益"]);
  assert.deepEqual(t({ stock_id: "2646", name: "星宇航空", cost: 28, close: null }), ["尚無收盤價，更新後會自動顯示"]);
  assert.deepEqual(t({ stock_id: "0056", name: "x", cost: 1, close: 2, stop: 1 }), []);
});

test("交易紀錄：明細和賣出照日期排，賣出不重複；沒有明細的那檔登記就是一筆", () => {
  const rows = [{ id: 1, stock_id: "0056", name: "高股息", shares: 2500, cost: 36, bought_on: "2025-03-10" }, { id: 2, stock_id: "2330", name: "台積電", shares: 50, cost: 1580, bought_on: "2026-11-12" }];
  const logs = { 1: { entries: [{ id: 1, kind: "open", date: "2025-03-10", shares: 2000, price: 35 }, { id: 2, kind: "buy", date: "2026-05-06", shares: 1000, price: 39.5 }, { id: 3, kind: "sell", date: "2026-06-01", shares: 500, trade_id: 9 }] }, 2: { entries: [] } };
  const trades = [{ id: 9, stock_id: "0056", shares: 500, cost: 36, price: 40, sold_on: "2026-06-01", bought_on: "2025-03-10", pnl: 1900, fees: 100, market: "tw" }];
  const list = R.records(rows, logs, trades);
  assert.deepEqual(list.map((x) => `${x.name} ${x.h.stock_id}`), ["原有持股 2330", "賣出 0056", "買進 0056", "原有持股 0056"]);
  assert.equal(new Set(list.map((x) => x.key)).size, 4);
  assert.deepEqual(R.records(rows, { 2: logs[2] }, []).length, 1); // 明細還沒讀到的不列
  // 沒有明細、又賣過：登記的股數已經扣掉賣的
  const left = R.records([rows[0]], { 1: { entries: [] } }, [{ ...trades[0], id: 7 }]).find((x) => x.kind === "first");
  assert.deepEqual([left.name, R.logLine(left).right, R.lotRows(rows[0], [left], 1).rows[0].name], ["原有持股", "剩 2,500 股", "剩餘"]);
  assert.equal(R.logLine(list[3]).right, "2,000 股"); // 沒有少掉的不寫「剩」
  const line = R.logLine(list[1]);
  assert.deepEqual([line.right, line.cls, line.after], ["+1,900", "pos", "手續費、證交稅 100"]);
});

test("第一步：一檔都沒有只列能登記新股票的；已經有的那檔不用再登記", () => {
  assert.deepEqual(R.kindsFor([...R.MAIN, ...R.OTHER], { none: true }), ["buy", "have", "transfer_in"]);
  assert.ok(!R.kindsFor(R.OTHER, { held: true }).includes("have"));
  assert.deepEqual([...R.MAIN, ...R.OTHER].sort(), Object.keys(R.ASK).sort());
});

test("買來的那幾筆一筆一列：賺賠照那一筆的成交價算；之後賣過、分割、照券商改過的不算（使用者 12/27 的券商明細）", () => {
  const h = { id: 1, stock_id: "0056", shares: 300, cost: 20, close: 30 }, e = (id, kind, date, shares, price) => ({ id, key: `1-${id}`, kind, date, shares, price, h, name: kind });
  const go = (list, hh = h) => R.lotRows(hh, list, 0.6), buys = [e(2, "buy", "2026-02-02", 100, 25), e(1, "open", "2026-01-05", 200, 20)];
  const a = go([...buys, e(3, "cash_dividend", "2026-03-01")]);
  assert.deepEqual(a.rows.map((r) => [r.shares, r.price, Math.round(r.pnl) > 0, r.ret.toFixed(2)]), [["100", "25", true, "0.20"], ["200", "20", true, "0.50"]]);
  assert.deepEqual(a.rest.map((x) => x.kind), ["cash_dividend"]); // 配息不影響
  for (const k of ["sell", "split", "stock_dividend", "match", "cost_adjust"]) {
    assert.deepEqual(go([e(9, k, "2026-01-20", 50, 26), ...buys]).rows.map((r) => r.pnl == null), [false, true], k); // 只有在它之前買的不算
    assert.deepEqual(go([e(9, k, "2026-02-02", 50, 26), ...buys]).rows.map((r) => r.pnl == null), [true, true], k);
  }
  assert.ok(go(buys, { ...h, split: { up: 4 } }).rows.every((r) => r.pnl == null));
  assert.ok(go(buys, { ...h, close: null }).rows.every((r) => r.pnl == null));
  assert.equal(go([e(1, "transfer_in", "2026-01-05", 200, null)]).rows[0].price, "—");
});

test("只有一筆、後來賣掉一些：明細寫賣剩幾股，賺賠和上面總數一樣", () => {
  const h = { id: 3, stock_id: "00631L", name: "正二", shares: 900, cost: 45, close: 40, split: null };
  const x = { kind: "open", name: "原有持股", date: "2026-08-11", shares: 1000, price: 45 };
  const { rows } = R.lotRows(h, [{ kind: "sell", date: "2026-11-18" }, x], 0.6);
  assert.deepEqual([rows[0].name, rows[0].shares, rows[0].pnl], ["剩餘", "900", R.stockLine(h, 0.6).pnl]);
  assert.equal(R.lotRows(h, [{ kind: "match", date: "2026-11-18" }, x], 0.6).rows[0].pnl, null); // 照券商改過的還是說不準
});
