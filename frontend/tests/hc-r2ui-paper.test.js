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

test("從高點最多跌：和美股那頁同一種算法，起點是本金；不到兩天、沒有數字就是 null", () => {
  const c = (...v) => v.map((equity, i) => ({ date: `2026-10-0${i + 1}`, equity }));
  const near = (a, b) => assert.ok(Math.abs(a - b) < 1e-12, `${a} ≠ ${b}`);
  near(P.maxDrop(c(100, 120, 90, 130, 110), 100), -0.25);
  near(P.maxDrop(c(95, 98), 100), -0.05); // 第一天收盤就比本金少：從本金算
  assert.equal(P.maxDrop(c(100, 110, 120), 100), 0); // 一路往上
  near(P.maxDrop(c(100, null, 80, null), 100), -0.2); // 中間沒數字的那天跳過，不當成跌到 0
  for (const x of [null, undefined, [], c(100), c(100, null), c(null, null)]) assert.equal(P.maxDrop(x, 100), null);
  assert.equal(P.accountRows([{ id: "a", capital: 100, equity: 90, curve: c(100, 80, 90) }, { id: "b" }])[0].drop, 80 / 100 - 1);
  assert.equal(P.accountRows([{ id: "b" }])[0].drop, null);
});

test("帳戶名稱在（、＋、、的地方換行，合起來一字不差", () => {
  const n = "核心加衛星（七成 ETF 換檔規則＋三成個股）";
  assert.deepEqual(P.nameParts(n), ["核心加衛星", "（七成 ETF 換檔規則", "＋三成個股）"]);
  assert.deepEqual(P.nameParts("一半照 ETF 換檔規則、一半一直拿 0050"), ["一半照 ETF 換檔規則、", "一半一直拿 0050"]);
  for (const x of [n, "一直拿 0050", "＋", "a、、b（）", ""]) assert.equal(P.nameParts(x).join(""), x);
});

test("走勢圖：幾條線對到同一組日期，哪天沒有那條線就是 null（不會往前一天借）", () => {
  const r = P.toLines([{ name: "0050", color: "--off", data: [{ time: "2026-12-30", value: 1 }, { time: "2026-12-31", value: 2 }] },
    { name: "投票版", color: "#c98500", dashed: true, data: [{ time: "2026-12-29", value: 0 }, { time: "2026-12-31", value: 5 }] }]);
  assert.deepEqual(r.dates, ["2026-12-29", "2026-12-30", "2026-12-31"]);
  assert.deepEqual(r.series, [{ n: "0050", c: "var(--off)", dash: "", v: [null, 1, 2] }, { n: "投票版", c: "#c98500", dash: "4 3", v: [0, null, 5] }]);
  assert.deepEqual(P.toLines([]), { dates: [], series: [] });
});
