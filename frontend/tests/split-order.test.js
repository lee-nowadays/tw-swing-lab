// 記分割的先後順序：存之前先算給人看的，和後端跑同一份例子（tests/test_split_order.py）
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { after, derive, scaledText } from "../src/ledger.js";

const CASES = JSON.parse(readFileSync(new URL("../../tests/fixtures/split-order-cases.json", import.meta.url), "utf-8"));
const opt = { discount: 0.6, today: "2026-12-25" };
const h = { id: 1, stock_id: "0056", bought_on: "2026-01-05" };

for (const c of CASES) test(`分割的先後：${c.name}`, () => {
  const now = derive(c.entries), was = JSON.stringify(c.entries);
  const go = () => after({ h: { ...h, shares: now.shares, cost: now.cost }, entries: c.entries }, c.act, opt);
  if (c.error) { assert.throws(go, (e) => e.message.includes(c.error)); return; }
  const r = go();
  assert.equal(r.h.shares, c.shares);
  assert.ok(Math.abs(r.h.cost - c.cost) < 0.01, `${r.h.cost}，要 ${c.cost}`);
  assert.deepEqual(r.entries.filter((e) => e.kind === "split").map((e) => e.shares), c.splits);
  if (c.gross != null) assert.ok(Math.abs(r.sale.pnl + r.sale.fees - c.gross) < 0.01);
  assert.equal(JSON.stringify(c.entries), was); // 只是算給人看，畫面上的明細不能被改到
});

test("分割還沒登記：那天起的賣出先擋，之前的可以", () => {
  const due = { ...h, shares: 300, cost: 100, split: { date: "2026-06-15", up: 4, shares: 1200 } };
  const sell = (date, x = due) => after({ h: x, entries: [] }, { kind: "sell", shares: 100, price: 30, date }, opt);
  assert.throws(() => sell("2026-06-15"), /請先新增「股票分割」，再新增賣出/);
  assert.throws(() => sell("2026-06-20", { ...due, split: { ...due.split, up: null } }), /請先新增「調整股數、均價」/);
  assert.equal(sell("2026-06-14").h.shares, 200);
  assert.equal(scaledText(["2026-06-15"]), "2026/06/15 的股票分割股數已一起重算");
});
