import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import * as H from "../src/holdings.js";

const row = (shares, cost) => ({ stock_id: "9991", shares, cost });

test("個股頁你的持股：有一筆沒填均價，賺賠只算有均價的那幾股，和持倉頁一樣", () => {
  const rows = [row(1000, 100), row(1000, null)];
  const a = H.ofStock(rows, 120, 0.6);
  const page = H.totals(rows.map((r) => ({ ...r, close: 120 })), 0.6).tw; // 持倉頁的合計
  assert.equal(a.shares, 2000);
  assert.equal(a.value, 240000);
  assert.equal(a.cost, 100);
  assert.equal(Math.round(a.pnl), 19538);
  assert.equal(a.pnl, page.pnl);
  assert.equal(a.value, page.value);
  assert.equal(a.ret, page.ret);
});

test("每筆都有均價、都沒有、沒有收盤價：和以前一樣", () => {
  const all = H.ofStock([row(1000, 100), row(500, 130)], 120, 0.6);
  assert.deepEqual([all.shares, all.cost, all.value, all.pnl], [1500, 110, 180000, H.amounts({ stock_id: "9991", shares: 1500, cost: 110, close: 120 }, 0.6).pnl]);
  const none = H.ofStock([row(1000, null)], 120, 0.6);
  assert.deepEqual([none.shares, none.cost, none.value, none.pnl, none.ret], [1000, null, 120000, null, null]);
  const noClose = H.ofStock([row(1000, 100)], null, 0.6);
  assert.deepEqual([noClose.shares, noClose.cost, noClose.value, noClose.pnl], [1000, 100, null, null]);
});

test("個股頁用的是這一份算法", () => {
  const s = readFileSync(new URL("../src/views/StockView.vue", import.meta.url), "utf-8");
  assert.match(s, /ofStock\(rows, close, settings\.fee_discount\)/);
});
