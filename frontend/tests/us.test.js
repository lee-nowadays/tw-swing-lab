// 台股／美股開關和美股頁用到的字
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { marketOf, marketOfPath, only, pathFor, stockLink } from "../src/market.js";
import { holdingTodos } from "../src/look.js";
import { adrText, change, leverOf, leverText, placeText, quietText, spDay, spread, usBetaText, usHeadline, usRsText, usStaleText, usTrend } from "../src/us.js";

test("按開關停在同一種頁面；正在看某一檔就回個股頁開頭；「我的」網址不變", () => {
  assert.equal(pathFor("/", "us"), "/us");
  assert.equal(pathFor("/us", "tw"), "/");
  assert.equal(pathFor("/screen", "us"), "/us/screen");
  assert.equal(pathFor("/us/screen", "tw"), "/screen");
  assert.equal(pathFor("/stock/2330", "us"), "/us/stock");
  assert.equal(pathFor("/us/stock/NVDA", "tw"), "/stock");
  for (const p of ["/holdings", "/today", "/exposure", "/paper", "/details"]) assert.equal(pathFor(p, "us"), null);
});

test("網址和代號屬於哪一邊", () => {
  assert.deepEqual(["/", "/screen", "/stock/2330", "/us", "/us/stock/NVDA", "/holdings", "/usage"].map(marketOfPath), ["tw", "tw", "tw", "us", "us", null, null]);
  assert.equal(stockLink("BRK-B"), "/us/stock/BRK-B");
  assert.equal(stockLink("00631L"), "/stock/00631L");
  assert.equal(marketOf({ stock_id: "00631L" }), "tw");
  assert.deepEqual(only([{ stock_id: "0050" }, { stock_id: "NVDA" }, { stock_id: "ABC", market: "us" }], "us").map((x) => x.stock_id), ["NVDA", "ABC"]);
  assert.deepEqual(only(null, "tw"), []);
});

test("美股資料舊了、更新失敗要說；是最新的就不說", () => {
  const f = { stale: false, expected: "2026-12-24", failed_at: null };
  assert.equal(usStaleText("2026-12-24", f), "");
  assert.match(usStaleText("2026-12-22", { ...f, stale: true }), /停在 12\/22.*12\/24/);
  assert.match(usStaleText("2026-12-24", { ...f, failed_at: "x" }), /沒成功/);
});

test("標題：漲但多數股票弱要寫「但」，方向一致不寫", () => {
  assert.equal(usHeadline(0.52, 41), "標普 500 漲 0.5%，但只有 41% 的成分股站上 50 日線");
  assert.equal(usHeadline(0.5, 63), "標普 500 漲 0.5%，63% 的成分股站上 50 日線");
  assert.equal(usHeadline(-1, 63), "標普 500 跌 1.0%，但 63% 的成分股站上 50 日線");
  assert.equal(usHeadline(0.01, 63), "標普 500 幾乎沒動，63% 的成分股站上 50 日線");
  assert.equal(usHeadline(null, 63), "美股市場");
});

test("利差、和前幾天比：缺的不補", () => {
  assert.deepEqual(spread([4.1, null, 4], [3.6, 3.5, null]), [0.5, null, null]);
  assert.equal(change([1, 2, 5], 2), 4);
  assert.equal(change([null, 2], 1), null);
  assert.equal(change([], 1), null);
});

test("ADR：貴、便宜、沒有匯率、沒有台股收盤各說各的", () => {
  const a = { ratio: 5, twd: 1200, premium: 20, tw_id: "2330", tw_date: "2026-12-24", tw_close: 1000 };
  assert.match(adrText(a), /5 股台股.*貴 20\.0%/);
  assert.match(adrText({ ...a, premium: -3.2 }), /便宜 3\.2%/);
  assert.match(adrText({ ...a, twd: null }), /沒有匯率/);
  assert.match(adrText({ ...a, premium: null }), /沒有台股收盤/);
});

test("槓桿、反向 ETF 要講會耗損；一般的不講", () => {
  assert.equal(leverText(1), ""); assert.equal(leverText(null), "");
  assert.match(leverText(3), /3 倍槓桿/); assert.match(leverText(-1), /反向 1 倍/);
  assert.equal(leverOf(3), "3 倍槓桿"); assert.equal(leverOf(-3), "反向 3 倍"); assert.equal(leverOf(1), "");
});

test("個股的一句話", () => {
  assert.equal(usTrend({ d50: 2, d200: 10, h52: -1 }).word, "趨勢向上");
  assert.equal(usTrend({ d50: -2, d200: 10, h52: -9 }).word, "上升途中拉回");
  assert.equal(usTrend({ d50: 2, d200: -1, h52: -30 }).word, "趨勢偏弱");
  assert.match(usTrend({ d50: 2, d200: null, h52: null }).word, /算不出/);
  assert.match(usBetaText(1.5, 0.7), /跌 15%/); assert.match(usBetaText(-2, -0.9), /漲 20%/); assert.match(usBetaText(0.2, 0.1), /關係弱/);
});

test("標普 500 的指數還沒更新到那天：用同一天的 SPY，不拿前一天的", () => {
  const d = { date: "2026-12-24", indexes: { "^GSPC": { date: "2026-12-23", ret1: 0.8 } }, lines: { SPY: { ret1: 0.7 } } };
  assert.equal(spDay(d), 0.7);
  assert.equal(spDay({ ...d, indexes: { "^GSPC": { date: "2026-12-24", ret1: 0.71 } } }), 0.71);
  assert.equal(spDay(null), null);
});

test("提早收盤的日子講一聲；均線位置只說在哪一邊；RS 的說法對得上數字", () => {
  assert.match(quietText(0.3, "2026-12-24"), /12\/24.*0\.3 倍/); assert.equal(quietText(0.9, "2026-12-23"), ""); assert.equal(quietText(null), "");
  assert.equal(placeText(-15.2, 3), "收盤在 50 日線下 15.2%、200 日線上 3.0%");
  assert.equal(placeText(null, null), "還沒有均線資料");
  assert.match(usRsText(7), /九成的大型股弱/); assert.match(usRsText(20), /七成的大型股弱/); assert.match(usRsText(null, true), /ADR 不排/);
});

test("碰到停損價：美股的列在美股那一邊", () => {
  const rows = [{ id: 1, stock_id: "0050", close: 50, stop: 60 }, { id: 2, stock_id: "NVDA", close: 100, stop: 120 }, { id: 3, stock_id: "MSFT", close: 100, stop: 90 }];
  assert.deepEqual(holdingTodos(rows).map((x) => [x.key, !!x.us]), [["stop1", false], ["stop2", true]]);
});

test("換另一邊的網址要等那一頁打開才換幣別", () => {
  const bar = readFileSync(new URL("../src/components/MarketBar.vue", import.meta.url), "utf-8");
  assert.ok(bar.indexOf("if (!to) { setMarket(m)") > 0 && bar.match(/setMarket\(/g).length === 1);
});
