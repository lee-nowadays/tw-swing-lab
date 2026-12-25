// 模擬帳戶：晚開始的帳戶的走勢圖、先填好的開始日期
import { test } from "node:test";
import assert from "node:assert/strict";
import * as P from "../src/paper.js";

const bench = { started_on: "2026-10-01", capital: 1e6, equity: 1100000, return: 0.1, curve: [
  { date: "2026-10-01", equity: 1000000 }, { date: "2026-11-19", equity: 1050000 }, { date: "2026-12-16", equity: 1100000 }] };
test("淨值走勢：晚開始的帳戶，0050 那條線也從同一天、同樣本金開始", () => {
  const late = { started_on: "2026-11-19", capital: 1e6, equity: 1030000, return: 0.03 };
  const c = P.benchCurve(late, bench);
  assert.deepEqual(c.map((x) => x.date), ["2026-11-19", "2026-12-16"]);
  assert.equal(c[0].equity, 1e6);
  // 線的終點和「一直拿 0050」那格說的是同一個報酬
  assert.ok(Math.abs(c.at(-1).equity / late.capital - 1 - P.benchReturn(late, bench)) < 1e-12);
  assert.deepEqual(P.benchCurve({ ...late, started_on: "2026-10-01" }, bench), bench.curve);
  assert.deepEqual(P.benchCurve({ ...late, started_on: "2026-11-20" }, bench), []); // 沒有同一天的數字：不畫
  assert.deepEqual(P.benchCurve(late, undefined), []);
});

test("模擬帳戶的開始日期：以前選的太早了、現在不收，就不先填", () => {
  assert.equal(P.startPrefill({ start_on: "2026-01-05", earliest_start: "2026-02-20" }), null);
  assert.equal(P.startPrefill({ start_on: "2026-02-20", earliest_start: "2026-02-20" }), "2026-02-20");
  assert.equal(P.startPrefill({ start_on: "2026-01-05" }), "2026-01-05");
  assert.equal(P.startPrefill({ start_on: null, earliest_start: "2026-02-20" }), null);
});
