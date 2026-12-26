// 資產頁（wealth.js）：淨資產、實際曝險、大跌試算、風險線、和規則比。金額都是編的整數
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { askText, bankProblem, crash, isOld, lineMeans, lines, linesText, missingText, parseMonth, parts, pctText, ruleMatch, sameData, staleText, wan, warnings, wealth } from "../src/wealth.js";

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
  const w = wealth(H, { ...D, loans: [{ ...D.loans[0], left: 160000 }] }), by = (s) => Object.fromEntries(lines(w, s).map((l) => [l.key, l.state]));
  assert.deepEqual(by({}), { exposure_max: "unset", cash_min: "unset", months_min: "unset" });
  assert.deepEqual(by({ exposure_max: 195, cash_min: 30, months_min: 26 }), { exposure_max: "ok", cash_min: "ok", months_min: "ok" });
  assert.deepEqual(by({ exposure_max: 120, cash_min: 40, months_min: 30 }), { exposure_max: "over", cash_min: "over", months_min: "over" });
  const t = lines(w, { exposure_max: 120, cash_min: 40, months_min: 30 }).map((l) => l.text);
  assert.deepEqual(t, ["實際曝險是淨資產的 195%，超過你設的上限 120%", "現金占總資產 36.1%，低於你設的 40%", "現金夠付 26 個月的信貸，低於你設的 30 個月"]);
  assert.equal(lineMeans(120), "設 120%：大盤跌 30%，淨資產大約少 36%");
});

test("還沒填、讀不到匯率、沒填月付：不比，也說缺什麼", () => {
  const set = { exposure_max: 100, cash_min: 10, months_min: 6 };
  const st = (d) => lines(wealth(H, { ...D, ...d }), set).map((l) => l.state);
  assert.deepEqual(st({ cash: null, loans: null }), ["wait", "wait", "wait"]);
  assert.deepEqual(st({ loans: null }), ["wait", "ok", "wait"]);
  assert.deepEqual(st({ fx: null }), ["wait", "wait", "wait"]);
  assert.match(missingText(wealth(H, { ...D, fx: null })), /讀不到美元匯率/);
  assert.deepEqual(st({ loans: [] }), ["over", "ok", "na"]);
  assert.equal(st({ loans: [{ ...D.loans[0], left: 200000, monthly: null }] })[2], "wait");
  assert.match(missingText(wealth([{ stock_id: "1199", market: "tw", shares: 1, close: null }], D)), /1199 還沒有收盤價/);
});

test("負債比資產多：有設上限就提醒，不會除出怪數字", () => {
  const w = wealth(H, { ...D, loans: [{ ...D.loans[0], left: 900000 }] });
  assert.equal(w.ratio, null);
  const l = lines(w, { exposure_max: 500 })[0];
  assert.equal(l.state, "over");
  assert.match(l.text, /淨資產是負的，還有 NT\$390,000 跟著大盤漲跌，超過你設的曝險上限 500%/);
  assert.equal(crash(w, 0.1).share, null);
});

test("跟 ETF 換檔規則比：只講事實；兩檔都有時不說一致；剛換的那天說日期", () => {
  const [a, b] = H, day = "2026-01-05", st = (h, t) => ruleMatch(h, t).state;
  assert.deepEqual([st([a, b], "0050"), st([a], "0050"), st([a], "00631L"), st([b], "00631L"), st([a, b], "00631L"), st([], "0050"), st([a], null)],
    ["off", "ok", "off", "ok", "both", "na", "wait"]);
  assert.match(ruleMatch([a, { ...b, shares: 1 }], "00631L").text, /你兩檔都有（00631L NT\$50、0050 NT\$100,000）；規則沒說各放多少，這裡不比/);
  const all = warnings({ holdings: H, data: { ...D, lines: { exposure_max: 100 } }, target: "0050", date: day });
  assert.deepEqual(all.map((x) => x.key), ["line-exposure_max", "rule-off"]);
  assert.equal(all[1].text, "跟 ETF 換檔規則不一致：規則現在拿 0050，你登記的還有 00631L");
  assert.match(warnings({ holdings: H, data: null, target: "0050", date: day, flip: true })[0].text, /規則 (2026\/)?1\/5 剛換，現在拿 0050/);
  assert.doesNotMatch(JSON.stringify(all), /買|賣|換成|應該|建議/);
  assert.deepEqual(warnings({ holdings: H, data: null, target: "00631L" }), []); // 金額讀不到：只比規則
});

test("有股票沒算進去：不能說在線內，設了線的要說這次沒比（審查：以前變成假的安全）", () => {
  const h = [H[0], { ...H[1], close: null }], d = { ...D, lines: { exposure_max: 150, cash_min: 10 } };
  assert.deepEqual(lines(wealth(h, d), d.lines).map((l) => l.state), ["wait", "wait", "unset"]);
  const w = warnings({ holdings: h, data: d, target: "0050" });
  assert.equal(w[0].text, "2 條風險線這次沒比：00631L 還沒有收盤價，先不比");
  assert.deepEqual(lines(wealth([H[0], { ...H[1], split: { up: 22 } }], d), d.lines).map((l) => l.state), ["wait", "wait", "unset"]);
  assert.deepEqual(warnings({ holdings: h, data: { ...D, lines: {} }, target: null }), []); // 沒設線就不吵
  assert.match(linesText(lines(wealth(H, D), { exposure_max: 120, cash_min: 10 })), /你設的 2 條風險線：1 條超過、1 條在線內/);
  assert.equal(linesText(lines(wealth(H, D), {})), "還沒設風險線");
});

test("股票缺價不影響「現金夠付幾個月」；美元現金沒匯率才影響", () => {
  const h = [{ ...H[0], close: null }], loans = [{ ...D.loans[0], left: 900000, monthly: 20000 }], cash = [D.cash[0]];
  assert.deepEqual(lines(wealth(h, { ...D, loans, cash }), { months_min: 6 }).map((l) => l.state), ["unset", "unset", "over"]);
  assert.equal(lines(wealth(H, { ...D, loans, cash, fx: null }), { months_min: 6 })[2].state, "over"); // 只有美股缺匯率
  assert.equal(lines(wealth(H, { ...D, loans, fx: null }), { months_min: 6 })[2].state, "wait");
});

test("現金夠把信貸全部還清：不用比幾個月", () => {
  const l = lines(wealth(H, { ...D, loans: [{ ...D.loans[0], left: 10000, monthly: 20000 }] }), { months_min: 12 })[2];
  assert.deepEqual([l.state, l.nowText], ["ok", "夠全部還清"]);
  assert.equal(lines(wealth(H, { ...D, loans: [{ ...D.loans[0], left: 10000, monthly: null }] }), { months_min: 12 })[2].state, "ok");
});

test("金額是舊的：超過一個月，或之後又記過買賣", () => {
  assert.equal(staleText(D, "2026-02-05"), "");
  assert.match(staleText(D, "2026-02-06"), /有現金還是 (2026\/)?1\/5 填的；有信貸還是 (2026\/)?1\/5 填的，之後還掉的沒扣/);
  const ask = (stocks) => ({ ...D, lines: {}, unsettled: { day: "2026-01-05", stocks, upto: "x" } });
  assert.match(askText(ask(["0050", "2330"])), /1\/5 記過 0050、2330 的買賣，現金跟著改了嗎？/);
  assert.match(askText({ unsettled: { ...ask(["0050"]).unsettled, due: "2026-01-07" } }), /錢可能 1\/7 才扣或入帳/);
  assert.match(askText(ask(["1", "2", "3", "4"])), /1、2、3 等 4 檔/);
  assert.equal(askText({ ...D, unsettled: null }), "");
  assert.equal(warnings({ holdings: H, data: ask(["0050"]), target: "00631L" })[0].key, "cash-ask"); // 同一天記的也要問，排最前面
});

test("一樣的內容：順序、空白不算；大到沒意義的百分比不寫一長串", () => {
  assert.ok(sameData([{ a: 1, b: null }], [{ b: undefined, a: 1 }]));
  assert.ok(!sameData([{ a: 1 }], [{ a: 1 }, { a: 1 }]));
  assert.ok(!sameData(null, []));
  assert.deepEqual([pctText(1.361), pctText(100000), pctText(null)], ["136.1%", "超過 999%", "—"]);
});

test("欄位：像帳號的不收，年月、萬、舊資料", () => {
  assert.equal(bankProblem("國泰活存"), "");
  assert.equal(bankProblem(" "), "要填");
  assert.match(bankProblem("國泰 0123-456"), /不要填帳號/);
  assert.match(bankProblem("０１２３４５６"), /不要填帳號/);
  assert.deepEqual(["2029/5", "202905", "118/5", "11805", "29/5", "2029年5月", "", "abc", "2029/13"].map(parseMonth), ["2029-05", "2029-05", "2029-05", "2029-05", "2029-05", "2029-05", null, "", ""]);
  assert.deepEqual([9999, 12000, 5870000, 99999999, 1234000000].map(wan), ["9,999", "1.2 萬", "587 萬", "1 億", "12 億 3,400 萬"]);
  assert.deepEqual([isOld({ on: "2026-01-05" }, "2026-02-05"), isOld({ on: "2026-01-05" }, "2026-02-06")], [false, true]);
});

test("金額不留在手機：網址帶 t（sw.js 不存），也不進 localStorage", () => {
  assert.match(read("moneystore.js"), /getNow\(`\/money\?t=\$\{Date\.now\(\)\}`\)/);
  assert.doesNotMatch(read("moneystore.js"), /setItem/);
  assert.doesNotMatch(read("api.js").match(/const CACHED = .*/)[0], /money/);
  assert.match(read("../public/sw.js"), /searchParams\.has\("t"\)/);
});

test("讀不到現金和信貸時，不能說今天沒有要你看的事", async () => {
  const { todayTodo } = await import("../src/site.js");
  assert.equal(todayTodo({ riskUnread: true }).headline, "讀不到現金和信貸，風險線這次沒比");
  assert.match(read("views/TodayView.vue"), /riskUnread: mineFailed\.value/);
  assert.match(read("todo.js"), /riskUnread:/);
});

test("存到一半斷線再按一次：網站上已經有了就不再記一筆", () => {
  const v = read("views/MoneyView.vue"), put = v.slice(v.indexOf("async function put("), v.indexOf("function open("));
  assert.match(put, /sameData\(data\.value\[k\], change\[k\]\)\)\) return "";/);
  assert.ok(put.indexOf("fill(was)") < put.indexOf("sameData"));
});

test("記完買賣：現金那份馬上重讀，不用等重新整理", async () => {
  const { api } = await import("../src/api.js"), { getMoney, moneyRev } = await import("../src/moneystore.js");
  const real = globalThis.fetch, got = [];
  globalThis.fetch = async (url, o) => { got.push(`${o.method} ${String(url).split("?")[0]}`); return new Response("{}", { status: 200, headers: { "content-type": "application/json" } }); };
  try {
    await getMoney(true); await getMoney();
    const n = moneyRev.n;
    await api.post("/holdings/1/sell", { shares: 1 });
    await getMoney();
    assert.deepEqual(got, ["GET /api/money", "POST /api/holdings/1/sell", "GET /api/money"]);
    assert.equal(moneyRev.n, n + 1);
  } finally { globalThis.fetch = real; }
});
