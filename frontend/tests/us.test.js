// 台股／美股開關和美股頁用到的字
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { marketOf, marketOfPath, only, pathFor, stockLink } from "../src/market.js";
import { inTwd } from "../src/holdings.js";
import { holdingTodos } from "../src/look.js";
import { closest, growth, growthTicks } from "../src/components/market/ticks.js";
import { adrText, change, finText, calmest, inYi, nextText, shortText, peCell, peText, quarterText, byDrop, leverOf, leverText, placeText, quietText, spDay, spread, usBetaText, usHeadline, usRsText, usStaleText, usTrend } from "../src/us.js";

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
  assert.match(usStaleText("2026-12-22", { ...f, stale: true }), /更新至 12\/22，12\/24 尚未更新/);
  assert.match(usStaleText("2026-12-24", { ...f, failed_at: "x" }), /更新失敗/);
});

test("標題：漲但多數股票弱要寫「但」，方向一致不寫", () => {
  assert.equal(usHeadline(0.52, 41), "標普 500 漲 0.5%，但只有 41% 的成分股站上 50 日線");
  assert.equal(usHeadline(0.5, 63), "標普 500 漲 0.5%，63% 的成分股站上 50 日線");
  assert.equal(usHeadline(-1, 63), "標普 500 跌 1.0%，但 63% 的成分股站上 50 日線");
  assert.equal(usHeadline(0.01, 63), "標普 500 持平，63% 的成分股站上 50 日線");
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
  assert.match(adrText(a), /5 股普通股.*溢價 20\.0%/);
  assert.match(adrText({ ...a, premium: -3.2 }), /折價 3\.2%/);
  assert.match(adrText({ ...a, twd: null }), /沒有匯率資料/);
  assert.match(adrText({ ...a, premium: null }), /沒有台股收盤價/);
});

test("槓桿、反向 ETF 要講會耗損；一般的不講", () => {
  assert.equal(leverText(1), ""); assert.equal(leverText(null), "");
  assert.match(leverText(3), /3 倍槓桿/); assert.match(leverText(-1), /反向 1 倍/);
  assert.equal(leverOf(3), "3 倍槓桿"); assert.equal(leverOf(-3), "反向 3 倍"); assert.equal(leverOf(1), "");
});

test("個股的一句話", () => {
  assert.equal(usTrend({ d50: 2, d200: 10, h52: -1 }).word, "站上 200 日線（乖離率 +10.0%）");
  assert.deepEqual(usTrend({ d50: -2, d200: 10, h52: -9 }), { word: "站上 200 日線（乖離率 +10.0%）", bits: ["跌破 50 日線（乖離率 −2.0%）", "距 52 週高點 −9.0%"] });
  assert.equal(usTrend({ d50: 2, d200: -1, h52: -30 }).word, "跌破 200 日線（乖離率 −1.0%）");
  assert.match(usTrend({ d50: 2, d200: null, h52: null }).word, /尚無 200 日線/);
  assert.match(usBetaText(1.5, 0.7), /跌 15%/); assert.match(usBetaText(-2, -0.9), /漲 20%/); assert.match(usBetaText(0.2, 0.1), /相關性低/);
});

test("標普 500 的指數尚未更新那天：用同一天的 SPY，不拿前一天的", () => {
  const d = { date: "2026-12-24", indexes: { "^GSPC": { date: "2026-12-23", ret1: 0.8 } }, lines: { SPY: { ret1: 0.7 } } };
  assert.equal(spDay(d), 0.7);
  assert.equal(spDay({ ...d, indexes: { "^GSPC": { date: "2026-12-24", ret1: 0.71 } } }), 0.71);
  assert.equal(spDay(null), null);
});

test("提早收盤的日子講一聲；均線位置說高或低多少；RS 的說法對得上數字", () => {
  assert.match(quietText(0.3, "2026-12-24"), /12\/24.*0\.3 倍/); assert.equal(quietText(0.9, "2026-12-23"), ""); assert.equal(quietText(null), "");
  assert.equal(placeText(-15.2, 3), "收盤跌破 50 日線（乖離率 −15.2%）、站上 200 日線（乖離率 +3.0%）");
  assert.equal(placeText(null, null), "尚無均線資料");
  assert.match(usRsText(7), /^近半年漲幅排名贏過 7% 的大型股$/); assert.match(usRsText(20), /^近半年漲幅排名贏過 20% 的大型股$/); assert.match(usRsText(null, true), /不含台股 ADR/);
});

test("碰到停損價：美股的列在美股那一邊", () => {
  const rows = [{ id: 1, stock_id: "0050", close: 50, stop: 60 }, { id: 2, stock_id: "NVDA", close: 100, stop: 120 }, { id: 3, stock_id: "MSFT", close: 100, stop: 90 }];
  assert.deepEqual(holdingTodos(rows).map((x) => [x.key, !!x.us]), [["stop1", false], ["stop2", true]]);
});

test("換另一邊的網址要等那一頁打開才換幣別", () => {
  const bar = readFileSync(new URL("../src/components/MarketBar.vue", import.meta.url), "utf-8");
  assert.ok(bar.indexOf("if (!to) { setMarket(m)") > 0 && bar.match(/setMarket\(/g).length === 1);
});

test("季別：季底落在下個月初的算前一個月，跨年寫開始那一年", () => {
  assert.equal(quarterText("2026-10-31"), "2026/8～10 月");
  assert.equal(quarterText("2026-11-01"), "2026/8～10 月");
  assert.equal(quarterText("2026-01-31"), "2025/11～1 月");
  assert.equal(quarterText("2027-01-02"), "2026/10～12 月");
  assert.equal(quarterText(null), "");
});

test("季財報的兩句話：沒有的說沒有，虧損寫虧損，外幣只說營收", () => {
  const f = (q, x = {}) => finText({ ccy: "USD", q: [q], yoy: null, eps_ly: null, ...x });
  assert.deepEqual(f({ rev: 115844e6, eps: 2.7 }, { yoy: 103.2, eps_ly: 1.3 }), ["營收 1,158 億美元，年增 103.2%", "每股盈餘 2.70 美元，去年同季 1.30 美元"]);
  assert.deepEqual(f({ rev: 5e9, eps: -0.4 }, { yoy: -3, eps_ly: -0.1 }), ["營收 50.0 億美元，年減 3.0%", "每股虧損 0.40 美元，去年同季 −0.10 美元"]);
  assert.deepEqual(f({ rev: null, eps: null }), ["營收：Yahoo 沒有這一季的資料", "每股盈餘：沒有這一季的資料"]);
  assert.deepEqual(f({ rev: 1e12, eps: null }, { ccy: "TWD", yoy: 30 }), ["營收 10,000 億台幣，年增 30.0%"]);
  assert.deepEqual(finText(null), []);
  assert.equal(inYi(null), "—");
});

test("本益比：有數字才寫，沒有就寫原因；和同類股中位數比", () => {
  const p = (x) => peText({ pe: 20, why: "", eps4: 5.1, sector: { n: 40, median: 25 }, ...x });
  assert.deepEqual(p({}), ["本益比 20.0 倍（近四季每股盈餘合計 5.10 美元）", "同類股中位數 25.0 倍，比同類股低 20%"]);
  assert.equal(p({ sector: { n: 40, median: 20.5 } })[1], "同類股中位數 20.5 倍，和同類股差不多");
  assert.equal(p({ sector: null }).length, 1);
  assert.match(p({ why: "*" }).at(-1), /一次性/);
  assert.equal(peCell(3.7, { pw: "*" }), "3.7*");
  assert.deepEqual(p({ pe: null, why: "虧損", eps4: -1.3 }), ["本益比：近四季合計每股虧損 1.30 美元，不適用"]);
  assert.deepEqual(p({ pe: null, why: "缺季", eps4: null }), ["本益比：近四季每股盈餘資料不全，不計算"]);
  assert.deepEqual(peText(null), []);
  assert.deepEqual([peCell(20, {}), peCell(null, { pw: "虧損" }), peCell(null, {})], ["20.0", "虧損", "—"]);
});

test("美股模擬帳戶：跌得少的排上面，QQQ 照規則那個永遠最後，尚未開始的不會壞", () => {
  const ids = (x) => byDrop(x).map((a) => a.id);
  assert.deepEqual(ids([{ id: "x", mdd: -0.2 }, { id: "rule", mdd: -0.01 }, { id: "y", mdd: -0.05 }]), ["y", "x", "rule"]);
  assert.deepEqual(ids([{ id: "x" }, { id: "rule" }, { id: "y" }]), ["x", "y", "rule"]);
});

test("倍數刻度：賠一半和賺一倍離 0 一樣遠；點圖挑最近的那條", () => {
  assert.ok(Math.abs(growth(-50) + growth(100)) < 1e-12 && growth(0) === 0);
  assert.ok(Number.isFinite(growth(-100)));
  assert.deepEqual(growthTicks(growth(-55), growth(1700)).ticks, [-50, 0, 100, 300, 700, 1500]);
  assert.deepEqual(growthTicks(growth(-5), growth(80)).ticks, [0, 50]);
  assert.equal(closest([10, null, 30, 24], 25), 3);
  assert.equal(closest([null, null], 5), null);
});

test("美股模擬帳戶：標出一直抱著的裡面跌最少的；太短、一樣就不標", () => {
  const a = (id, mdd) => ({ id, mdd, started_on: "2026-01-02" });
  assert.equal(calmest([a("x", -0.2), a("y", -0.05), a("z", -0.1), a("rule", -0.01), { id: "w" }], "2026-12-30"), "y");
  assert.equal(calmest([a("x", -0.2), a("y", -0.05)], "2026-03-01"), "");
  assert.equal(calmest([a("x", 0), a("y", 0)], "2026-12-30"), "");
  assert.equal(calmest([{ id: "x" }], "2026-12-30"), "");
});

test("下次財報日、放空餘額：估的說是估的，沒有的不寫", () => {
  assert.equal(nextText({ day: "2027-02-24", est: true }), "下次財報約 2/24（Yahoo 預估，可能變動）");
  assert.equal(nextText({ day: "2027-01-21", est: false }), "下次財報 1/21（Yahoo 標示已確認，仍可能變動）");
  assert.equal(nextText(null), "");
  assert.equal(shortText({ n: 1.5e6, pct: 15, chg: 50, days: 2.4, date: "2026-11-30" }), "占流通股・11/30 結算・比上次增加 50%・回補天數 2.4 天");
  assert.equal(shortText({ n: 1.5e6, pct: null, chg: -0.2, days: 0, date: "2026-11-30" }), "150 萬股・11/30 結算・和上次差不多");
  assert.equal(shortText(null), "");
});

test("台股加美股總市值換成台幣：沒有美股不顯示；沒有匯率不加", () => {
  const tw = { stock_id: "0050", shares: 1000, close: 90 }, us = { stock_id: "NVDA", market: "us", shares: 10, close: 200 };
  assert.equal(inTwd([tw], { rate: 30, date: "2026-12-24" }), null);
  assert.equal(inTwd([], { rate: 30 }), null);
  assert.equal(inTwd([tw, { ...us, close: null }], { rate: 30 }), null);
  const x = inTwd([tw, us, { stock_id: "2330", shares: 1, close: null }], { rate: 30, date: "2026-12-24" });
  assert.deepEqual([x.tw, x.us, x.usTwd, x.sum, x.share, x.missing], [90000, 2000, 60000, 150000, 0.4, ["2330"]]);
  assert.deepEqual([inTwd([us], { rate: 30 }).sum, inTwd([us], { rate: 30 }).tw], [60000, 0]);
  assert.equal(inTwd([tw, us], null).rate, null);
});
