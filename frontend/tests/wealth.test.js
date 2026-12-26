// 資產頁（wealth.js）：淨資產、實際曝險、大跌試算、風險線、和規則比。金額都是編的整數
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { bankProblem, crash, lineMeans, lines, missingText, oldText, parseMonth, parts, ruleMatch, wan, warnings, wealth } from "../src/wealth.js";

const read = (f) => readFileSync(new URL(`../src/${f}`, import.meta.url), "utf-8");
const H = [
  { stock_id: "0050", market: "tw", shares: 1000, close: 100 }, // 10 萬
  { stock_id: "00631L", market: "tw", shares: 2000, close: 50 }, // 10 萬，兩倍
  { stock_id: "TQQQ", market: "us", shares: 10, close: 100 }, // 1000 美元 = 3 萬，三倍
];
const on = "2026-01-05";
const D = { fx: { rate: 30, date: on }, lev: { TQQQ: 3 }, rev: 1, lines: {},
  cash: [{ bank: "甲銀行", ccy: "TWD", amount: 100000, on }, { bank: "乙銀行", ccy: "USD", amount: 1000, on }],
  loans: [{ bank: "丙銀行", left: 60000, rate: 3, monthly: 5000, end: "2029-05", on }] };

test("淨資產、曝險：美元換台幣，槓桿 ETF 照倍數，信貸從淨資產扣掉", () => {
  const w = wealth(H, D);
  assert.deepEqual([w.tw, w.us, w.cash, w.assets, w.debt, w.net], [200000, 30000, 130000, 360000, 60000, 300000]);
  assert.equal(w.exposure, 100000 + 200000 + 90000);
  assert.equal(w.ratio, 1.3);
  assert.equal(w.months, 26);
  assert.equal(w.interest, 1800);
  const p = parts(w);
  assert.deepEqual(p.map((x) => x.key), ["tw", "us", "cash"]);
  assert.equal(p.reduce((a, x) => a + x.pct, 0), 100);
});

test("大跌試算：照倍數乘，最多賠到 0；信貸不會變少", () => {
  const w = wealth(H, D);
  assert.equal(Math.round(crash(w, 0.1).loss), 10000 + 20000 + 9000);
  assert.equal(Math.round(crash(w, 0.5).loss), 50000 + 100000 + 30000); // TQQQ 1.5 倍也只賠光 3 萬
  assert.equal(Math.round(crash(w, 0.1).left), 261000);
  const inv = wealth([{ stock_id: "00632R", market: "tw", shares: 1000, close: 10 }], { ...D, loans: [] });
  assert.equal(crash(inv, 0.1).loss, -1000); // 反向的會賺
});

test("風險線：沒設不比，超過才提醒，剛好等於不算超過", () => {
  const w = wealth(H, D), by = (s) => Object.fromEntries(lines(w, s).map((l) => [l.key, l.state]));
  assert.deepEqual(by({}), { exposure_max: "unset", cash_min: "unset", months_min: "unset" });
  assert.deepEqual(by({ exposure_max: 130, cash_min: 30, months_min: 26 }), { exposure_max: "ok", cash_min: "ok", months_min: "ok" });
  assert.deepEqual(by({ exposure_max: 120, cash_min: 40, months_min: 30 }), { exposure_max: "over", cash_min: "over", months_min: "over" });
  const t = lines(w, { exposure_max: 120, cash_min: 40, months_min: 30 }).map((l) => l.text);
  assert.deepEqual(t, ["實際曝險是淨資產的 130%，超過你設的上限 120%", "現金占總資產 36.1%，低於你設的 40%", "現金夠付 26 個月的信貸，低於你設的 30 個月"]);
  assert.equal(lineMeans(120), "設 120%，等於大盤跌 30% 時最多大約賠掉淨資產的 36%");
});

test("還沒填、讀不到匯率、沒填月付：不比，也說缺什麼", () => {
  const set = { exposure_max: 100, cash_min: 10, months_min: 6 };
  const st = (d) => lines(wealth(H, { ...D, ...d }), set).map((l) => l.state);
  assert.deepEqual(st({ cash: null, loans: null }), ["wait", "wait", "wait"]);
  assert.deepEqual(st({ loans: null }), ["wait", "ok", "wait"]);
  assert.deepEqual(st({ fx: null }), ["wait", "wait", "wait"]);
  assert.match(missingText(wealth(H, { ...D, fx: null })), /讀不到美元匯率/);
  assert.deepEqual(st({ loans: [] }), ["over", "ok", "na"]);
  assert.equal(st({ loans: [{ ...D.loans[0], monthly: null }] })[2], "wait");
  assert.match(missingText(wealth([{ stock_id: "1199", market: "tw", shares: 1, close: null }], D)), /1199 還沒有收盤價/);
});

test("負債比資產多：有設上限就提醒，不會除出怪數字", () => {
  const w = wealth(H, { ...D, loans: [{ ...D.loans[0], left: 900000 }] });
  assert.equal(w.ratio, null);
  const l = lines(w, { exposure_max: 500 })[0];
  assert.equal(l.state, "over");
  assert.match(l.text, /負債比資產多/);
  assert.equal(crash(w, 0.1).share, null);
});

test("跟 ETF 換檔規則比：只看有沒有，不比占幾成；只講事實", () => {
  const [a, b] = H, day = "2026-01-05";
  assert.equal(ruleMatch([a, b], "0050", day).state, "off");
  assert.match(ruleMatch([a, b], "0050", day).text, /保守狀態，做法是拿 0050；你登記的還有 00631L，市值 NT\$100,000。/);
  assert.equal(ruleMatch([a], "0050").state, "ok");
  assert.equal(ruleMatch([a], "00631L").state, "off");
  assert.equal(ruleMatch([a, b], "00631L").state, "ok");
  assert.equal(ruleMatch([], "0050").state, "na");
  assert.equal(ruleMatch([a, b], null).state, "wait");
  const all = warnings({ holdings: H, data: { ...D, lines: { exposure_max: 100 } }, target: "0050", date: day });
  assert.deepEqual(all.map((x) => x.key), ["line-exposure_max", "rule-off"]);
  assert.equal(all[1].text, "跟 ETF 換檔規則不一致：規則現在拿 0050，你登記的還有 00631L");
  assert.doesNotMatch(JSON.stringify(all), /買|賣|換成|應該|建議/);
  assert.deepEqual(warnings({ holdings: H, data: null, target: "00631L" }), []); // 金額讀不到：只比規則
});

test("欄位：像帳號的不收，年月、萬、舊資料", () => {
  assert.equal(bankProblem("國泰活存"), "");
  assert.equal(bankProblem(" "), "要填");
  assert.match(bankProblem("國泰 0123-456"), /不要填帳號/);
  assert.match(bankProblem("０１２３４５６"), /不要填帳號/);
  assert.deepEqual(["2029/5", "202905", "118/5", "11805", "29/5", "2029年5月", "", "abc", "2029/13"].map(parseMonth), ["2029-05", "2029-05", "2029-05", "2029-05", "2029-05", "2029-05", null, "", ""]);
  assert.deepEqual([9999, 12000, 5870000, 99999999, 1234000000].map(wan), ["9,999", "1.2 萬", "587 萬", "1 億", "12 億 3,400 萬"]);
  assert.equal(oldText({ on: "2026-01-05" }, "2026-02-05"), "");
  assert.match(oldText({ on: "2026-01-05" }, "2026-02-06", true), /之後還掉的還沒扣/);
});

test("金額不留在手機：網址帶 t（sw.js 不存），也不進 localStorage", () => {
  assert.match(read("moneystore.js"), /getNow\(`\/money\?t=\$\{Date\.now\(\)\}`\)/);
  assert.doesNotMatch(read("moneystore.js"), /setItem/);
  assert.doesNotMatch(read("api.js").match(/const CACHED = .*/)[0], /money/);
  assert.match(read("../public/sw.js"), /searchParams\.has\("t"\)/);
});
