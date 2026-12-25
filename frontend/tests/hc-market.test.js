// 市場、選股、個股、部位分析：資料還沒收齊或缺數字時，不能照樣寫成一般的數字
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { flowGapText, revenueNote, revenueWaiting } from "../src/freshness.js";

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
  assert.match(read("ScreenView"), /revenueNote\(/);
  assert.match(read("MarketView"), /revenueNote\(/);
});

test("部位分析：持有的普通股還沒有這個月營收的，列出名字", () => {
  const rows = [{ id: "1101", n: "甲", ind: "水泥工業", rv: 3 }, { id: "1102", n: "乙", ind: "水泥工業" },
    { id: "0050", n: "丙", ind: "ETF", etf: true }, { id: "1103", n: "丁" }]; // 丁不在選股表（停牌），不知道有沒有
  assert.equal(revenueWaiting(rows, 202611, pub), "1102 乙 還沒有 11 月營收，這裡先不會提醒年減。");
  assert.equal(revenueWaiting(rows, 202611, { ...pub, complete: true, status: "complete" }), "");
  assert.equal(revenueWaiting(rows.slice(0, 1), 202611, pub), "");
});
