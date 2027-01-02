// 市場、選股、個股、部位分析：資料還沒收齊或缺數字時，不能照樣寫成一般的數字
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { flowGapText, revenueNote, revenueWaiting } from "../src/freshness.js";
import { metricsNow } from "../src/metrics.js";
import { weighted } from "../src/exposure.js";

const read = (p) => readFileSync(new URL(`../src/views/${p}.vue`, import.meta.url), "utf-8");

// ---------- 三大法人 ----------
test("三大法人今天沒收齊：說哪天，數字用今天那格（空的），不拿前一天的當今天", () => {
  const dates = ["2026-12-10", "2026-12-11", "2026-12-14", "2026-12-15", "2026-12-16", "2026-12-17"];
  assert.equal(flowGapText(dates, [1, 2, 3, 4, 5, 6]), "");
  assert.match(flowGapText(dates, [1, 2, 3, 4, 5, null]), /^12\/17 的三大法人/);
  assert.match(flowGapText(dates, [1, 2, 3, null, 5, null]), /^12\/15、12\/17 的三大法人/);
  assert.equal(flowGapText(dates, [null, 2, 3, 4, 5, 6]), ""); // 不在近 5 日裡
  assert.equal(flowGapText(dates, undefined), "");
  assert.doesNotMatch(read("MarketView"), /last\(F\.(foreign|trust|dealer)/);
});

// ---------- 月營收公布中 ----------
const pub = { month: "2026-11", reported: 24, expected: 159, deadline: "2026-12-10", complete: null, status: "publishing" };
test("月營收公布中和沒收齊都要先說一聲，收齊了不說", () => {
  assert.match(revenueNote(pub), /11 月營收已收 24 家.*公布中/);
  assert.match(revenueNote({ ...pub, complete: false, status: "incomplete" }), /還沒收齊/);
  assert.equal(revenueNote({ ...pub, complete: true, status: "complete" }), "");
  assert.equal(revenueNote(null), "");
  assert.match(read("ScreenView"), /revenueCaveat\(/); // 裡面用 revenueNote
  assert.match(read("MarketView"), /revenueNote\(/);
});

test("部位分析：持有的普通股還沒有這個月營收的，列出名字", () => {
  const rows = [{ id: "1101", n: "甲", ind: "水泥工業", rv: 3 }, { id: "1102", n: "乙", ind: "水泥工業" },
    { id: "0050", n: "丙", ind: "ETF", etf: true }, { id: "1103", n: "丁" }]; // 丁不在選股表（停牌），不知道有沒有
  assert.equal(revenueWaiting(rows, 202611, pub), "1102 乙 還沒有 11 月營收，這裡先不會提醒年減。");
  assert.equal(revenueWaiting(rows, 202611, { ...pub, complete: true, status: "complete" }), "");
  assert.equal(revenueWaiting(rows.slice(0, 1), 202611, pub), "");
});

// ---------- 個股頁：選股表和股價不是同一天 ----------
test("選股表和股價不是同一天：漲跌用這頁自己的股價算", () => {
  const bars = Array.from({ length: 130 }, (_, i) => ({ d: `d${i}`, c: 100 + i }));
  const metrics = { r1: -0.5, r5: 9, r20: 9, r60: 9, r120: 9, rs: 70 };
  const same = { date: "2026-12-16", screener_date: "2026-12-16", bars, metrics };
  assert.equal(metricsNow(same), metrics);
  assert.equal(metricsNow({ ...same, screener_date: null }), metrics);
  const pct = (k) => (229 / (229 - k) - 1) * 100;
  // 選股表還沒更新到今天；或這檔停牌、好幾天沒成交（股價停在 12/10，選股表 12/16 那天寫 0.00%）
  for (const x of [{ screener_date: "2026-12-15" }, { date: "2026-12-10" }]) {
    const m = metricsNow({ ...same, ...x });
    for (const [k, n] of [["r1", 1], ["r5", 5], ["r20", 20], ["r60", 60], ["r120", 120]]) assert.ok(Math.abs(m[k] - pct(n)) < 1e-9, k);
    assert.equal(m.rs, 70);
  }
  assert.equal(metricsNow({ ...same, screener_date: "2026-12-15", bars: bars.slice(-3) }).r5, null); // 天數不夠
  assert.deepEqual(metricsNow({ ...same, metrics: null }), {});
  assert.match(read("StockView"), /screener_date/);
});

// ---------- 選股條件 ----------
test("全部欄位都空的一列，只會出現在「全部」", () => {
  const src = read("ScreenView");
  const body = src.slice(src.indexOf("const presets = ["), src.indexOf("\n];", src.indexOf("const presets = [")) + 3);
  const presets = new Function("watch", `${body} return presets;`)({ ids: [] });
  const row = Object.fromEntries(["r1", "r5", "r20", "h52", "d200", "rs", "ry", "ts", "f5", "lv5", "ssr", "mp5", "vr"].map((k) => [k, null]));
  assert.deepEqual(presets.filter((p) => p.f({ id: "1101", ...row, d50: null })).map((p) => p.k), ["all"]);
  assert.deepEqual(presets.filter((p) => p.f({ id: "1101", ...row, d50: 5 })).map((p) => p.k), ["all"]); // 上市不滿一年、在 50 日線上
  assert.ok(presets.find((p) => p.k === "high").f({ ...row, h52: -2, d50: 5 }));
});

// ---------- 部位分析的加權平均 ----------
test("缺數字的持股不當成 0：只除以有數字的權重，並說出缺哪幾檔", () => {
  const rows = [{ id: "1101", w: 60, vol: 30, d50: 2 }, { id: "1102", w: 40, vol: 20, d50: -1 }];
  const above = (x) => (x.d50 == null ? null : x.d50 > 0 ? 100 : 0);
  assert.deepEqual(weighted(rows, (x) => x.vol), { v: 26, missing: [] });
  assert.deepEqual(weighted(rows, above), { v: 60, missing: [] });
  const gap = [...rows, { id: "1103", w: 100, vol: null }, { id: "1104", w: null }]; // 1104 沒有收盤價，別處已經寫了
  assert.deepEqual(weighted(gap, (x) => x.vol), { v: 26, missing: ["1103"] });
  assert.deepEqual(weighted(gap, above), { v: 60, missing: ["1103"] });
  assert.deepEqual(weighted([{ id: "1103", w: 100 }], above), { v: null, missing: ["1103"] });
  assert.deepEqual(weighted([], above), { v: null, missing: [] });
  assert.doesNotMatch(read("ExposureView"), /x\[k\] \?\? 0/);
});
