// 「記一筆」存之前先算給人看：和後端跑同一份例子（後端那邊在 tests/test_ledger_cases.py）
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { after, derive, sharesOn } from "../src/ledger.js";
import { amounts } from "../src/holdings.js";

const CASES = JSON.parse(readFileSync(new URL("../../tests/fixtures/ledger-cases.json", import.meta.url), "utf-8"));
const near = (a, b, m) => (b == null ? assert.equal(a, null, m) : assert.ok(Math.abs(a - b) < 1e-5, `${m}：${a}，要 ${b}`));

for (const c of CASES) test(`明細算股數、均價：${c.name}`, () => {
  if (c.error) { assert.throws(() => derive(c.entries)); return; }
  const r = derive(c.entries);
  assert.deepEqual([r.shares, r.dividends], [c.shares, c.dividends]);
  near(r.cost, c.cost, c.name);
  r.rows.forEach((x, i) => { assert.equal(x.after_shares, c.after[i][0]); near(x.after_cost, c.after[i][1], c.name); });
});

const h = { id: 1, stock_id: "0056", shares: 3000, cost: 36.5, bought_on: "2025-03-10", stop: 30 };
const opt = { discount: 0.6, today: "2026-12-25" };
const act = (x, entries = [], who = h) => after({ h: who, entries }, x, opt);

test("第一次記明細：原本登記的先放最前面，買進日比較早就用那天", () => {
  const r = act({ kind: "buy", shares: 1000, price: 40, date: "2025-01-02" });
  assert.deepEqual([r.h.shares, r.h.cost], [4000, 37.3835]); // 買進手續費 40,000 的 6 折 34 元算進均價，和券商一樣
  assert.deepEqual(r.entries.map((e) => [e.kind, e.date]), [["open", "2025-01-02"], ["buy", "2025-01-02"]]);
  assert.equal(r.h.stop, 30);
});

test("賣出：扣手續費和稅；賣光就沒有這一檔；超過現在的股數記不進去", () => {
  const r = act({ kind: "sell", shares: 1000, price: 40, date: "2026-12-25" });
  // 只扣賣出 40000 的手續費 6 折 34 元、ETF 稅 40 元；買進的已經在均價裡，不再扣一次
  assert.equal(r.sale.fees, 74);
  assert.equal(r.sale.pnl, 3426);
  assert.deepEqual([r.h.shares, r.h.cost], [2000, 36.5]);
  assert.equal(act({ kind: "sell", shares: 3000, price: 40, date: "2026-12-25" }).h, null);
  assert.throws(() => act({ kind: "sell", shares: 3001, price: 40, date: "2026-12-25" }), /最多可賣出 3,000 股/);
  assert.equal(act({ kind: "sell", shares: 5, price: 600, date: "2026-12-25" }, [], { ...h, stock_id: "QQQ" }).sale.fees, 0);
  assert.equal(act({ kind: "sell", shares: 5, price: 40, date: "2026-12-25" }, [], { ...h, cost: null }).sale.pnl, null);
});

const log = derive([{ id: 1, kind: "open", date: "2026-06-01", shares: 1000, price: 50 }, { id: 2, kind: "buy", date: "2026-08-01", shares: 1000, price: 60 }]).rows;
const h2 = { ...h, shares: 2000, cost: 55 };
test("補記以前的賣出：用那天的均價，那天股數不夠就擋下來", () => {
  const r = act({ kind: "sell", shares: 400, price: 58, date: "2026-07-01" }, log, h2);
  assert.equal(Math.round(r.sale.pnl + r.sale.fees), (58 - 50) * 400);
  assert.equal(r.h.shares, 1600);
  assert.throws(() => act({ kind: "sell", shares: 1200, price: 58, date: "2026-07-01" }, log, h2), /2026\/07\/01 當天只持有 1,000 股/);
});

test("照券商改：沒有明細直接改；有明細記在今天，今天改過就改那一筆；一樣就不多記", () => {
  const a = act({ kind: "match", shares: 2500, price: null, date: null });
  assert.deepEqual([a.h.shares, a.h.cost, a.h.bought_on, a.entries.length], [2500, null, null, 0]);
  const b = act({ kind: "match", shares: 1900, price: 54 }, log, h2);
  assert.deepEqual([b.h.shares, b.h.cost, b.entries.length], [1900, 54, 3]);
  const again = act({ kind: "match", shares: 1800, price: 53 }, b.entries, b.h);
  assert.deepEqual([again.h.shares, again.entries.length], [1800, 3]);
  assert.equal(act({ kind: "match", shares: 2000, price: 55 }, log, h2).entries.length, 2);
  assert.throws(() => act({ kind: "match", shares: 2000, price: null }, log, h2), /請填寫均價/);
});

test("改一筆、刪一筆；刪到沒有股數不行；分割那天之前有幾股", () => {
  assert.equal(act({ kind: "edit", id: 2, body: { shares: 500 } }, log, h2).h.shares, 1500);
  assert.equal(act({ kind: "drop", id: 2 }, log, h2).h.shares, 1000);
  assert.throws(() => act({ kind: "drop", id: 1 }, [log[0]], h2), /算出來股數是 0/);
  assert.equal(sharesOn(h2, log, "2026-07-01"), 1000);
  assert.equal(sharesOn(h2, log, "2026-08-01"), 2000);
  assert.equal(sharesOn(h, [], "2020-01-01"), 3000);
});

test("「買了」填成交價，手續費算進均價；賣掉的賺賠和持股頁「未實現損益」一樣；美股不估", () => {
  const { h: n } = after({ h: null }, { kind: "buy", stock_id: "2330", shares: 1000, price: 50, date: "2026-12-25" }, opt);
  assert.equal(n.cost, 50.042); // 50,000 的 6 折手續費 42 元
  assert.equal(after({ h: null }, { kind: "buy", stock_id: "KO", shares: 10, price: 50, date: "2026-12-25" }, opt).h.cost, 50);
  assert.equal(after({ h: null }, { kind: "have", stock_id: "2330", shares: 1000, price: 50, date: "2026-12-25" }, opt).h.cost, 50); // 照券商均價填的，已經含了
  const mine = { ...h, stock_id: "2330", shares: 1000, cost: 50.042, close: 55 };
  const sale = act({ kind: "sell", shares: 1000, price: 55, date: "2026-12-25" }, [], mine).sale;
  assert.equal(Math.round(sale.pnl), Math.round(amounts(mine, 0.6).pnl));
  const old = [{ id: 1, kind: "open", date: "2026-06-01", shares: 1000, price: 50 }, { id: 2, kind: "buy", date: "2026-08-01", shares: 1000, price: 60, fee: 51 }];
  assert.equal(act({ kind: "edit", id: 2, body: { price: 70, fee: null } }, old, h2).h.cost, 60.0295); // 改了價錢：手續費重估成 59
  const bare = old.map(({ fee, ...x }) => x); // 以前沒記手續費的：只改日期，均價不變
  assert.equal(act({ kind: "edit", id: 2, body: { date: "2026-08-02", shares: 1000, price: 60, fee: null } }, bare, h2).h.cost, 55);
});
