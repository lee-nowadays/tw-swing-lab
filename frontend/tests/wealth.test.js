// 資產頁（wealth.js）：淨資產、實際曝險、大跌試算、風險線、和規則比。金額都是編的整數
import { mock, test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { MONTHS, allTwice, askText, bankProblem, bust, crash, etfOf, gapText, isOld, lines, loanGuess, missingText, parseMonth, parts, pctText, remain, ruleMatch, sameData, staleText, wan, warnings, wealth } from "../src/wealth.js";
import { changeText, dayRow, netOf, series } from "../src/wealthlog.js";

const read = (f) => readFileSync(new URL(`../src/${f}`, import.meta.url), "utf-8");
const H = [
  { stock_id: "0050", market: "tw", shares: 1000, close: 100 }, // 10 萬
  { stock_id: "00631L", market: "tw", shares: 2000, close: 50 }, // 10 萬，兩倍
  { stock_id: "TQQQ", market: "us", shares: 10, close: 100 }, // 1000 美元 = 3 萬，三倍
];
const on = "2026-01-05";
mock.timers.enable({ apis: ["Date"], now: new Date("2026-06-15T12:00:00+08:00") }); // 今年的日期不寫年份：固定在 2026，不然一換年就不過
const D = { fx: { rate: 30, date: on }, lev: { TQQQ: 3 }, rev: 1, lines: {},
  cash: [{ bank: "甲銀行", ccy: "TWD", amount: 100000, on }, { bank: "乙銀行", ccy: "USD", amount: 1000, on }],
  loans: [{ bank: "丙銀行", left: 60000, rate: 3, monthly: 5000, end: "2029-05", on }] };

// 0050 現在 100、最高點 125：標準是 55 元以下
const E = etfOf({ core: { prices: { "0050": 100 }, peak: { price: 125, date: on } } });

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

test("大跌試算：正二照過去大跌的實際跌幅，跌五成不會歸零；信貸不會變少", () => {
  const w = wealth(H, D), near = (a, b) => assert.ok(Math.abs(a - b) < 1e-6 * Math.max(1, Math.abs(b)), `${a} ${b}`);
  near(crash(w, 0.5).loss, 50000 + 100000 * (1 - 0.5 ** 2.2) + 30000 * (1 - 0.5 ** 3.3));
  near(crash(w, 0.1).left, 300000 - crash(w, 0.1).loss);
  const inv = wealth([{ stock_id: "00632R", market: "tw", shares: 1000, close: 10 }], { ...D, loans: [] });
  near(crash(inv, 0.1).loss, -1000); // 反向的會賺
  assert.deepEqual([remain(1, 0.3), remain(2, 0), remain(2, 1), remain(3, 1)], [0.7, 1, 0, 0]);
});

test("正二的跌幅：跟過去六次大跌（0050 跌多少、正二跌多少）差不到 8 個百分點，平均不偏", () => {
  // 2015、2020、2022、2025、2026 真的 00631L；2008 模擬正二（research/stress-2x）
  const real = [[0.21, 0.417], [0.282, 0.521], [0.329, 0.511], [0.265, 0.551], [0.275, 0.493], [0.558, 0.835]];
  const gap = real.map(([x, y]) => 1 - remain(2, x) - y);
  for (const g of gap) assert.ok(Math.abs(g) < 0.08, `${g}`);
  assert.ok(Math.abs(gap.reduce((a, b) => a + b, 0) / gap.length) < 0.015);
});

test("風險檢查：現金夠付幾個月、0050 跌到多少還不清信貸；剛好等於不算沒到", () => {
  const w = wealth(H, { ...D, loans: [{ ...D.loans[0], left: 160000 }] }), by = (s) => Object.fromEntries(lines(w, s, E).map((l) => [l.key, l.state]));
  assert.equal(E.limit, 55);
  assert.deepEqual(by({}), { months_min: "ok", bust: "ok" });
  assert.deepEqual(by({ exposure_max: 195, cash_min: 30, months_min: 26 }), { months_min: "ok", bust: "ok", exposure_max: "ok", cash_min: "ok" });
  const t = lines(w, { exposure_max: 120, cash_min: 40, months_min: 30 }, E).filter((l) => l.state === "over").map((l) => l.text);
  assert.deepEqual(t, ["現金只夠繳 26 個月信貸，低於自訂標準 30 個月", "曝險比例 195%，超過自訂上限 120%", "現金占總資產 36.1%，低於自訂下限 40%"]);
});

test("跌到多少還不清信貸：算回去淨資產真的是 0；現金夠還就不會；已經不夠還就說現在就還不清", () => {
  const d = (left, cash = 100000) => ({ ...D, cash: cash ? [{ ...D.cash[0], amount: cash }] : [], loans: [{ ...D.loans[0], left }] }), h = H.slice(0, 2); // 股票 20 萬
  const one = (left, cash, hs = h, etf = E) => lines(wealth(hs, d(left, cash)), {}, etf).find((l) => l.key === "bust");
  const w = wealth(h, d(200000)), b = bust(w), p = Math.ceil(100 * (1 - b));
  assert.ok(Math.abs(crash(w, b).left) < 1);
  assert.deepEqual([one(200000).state, one(200000).nowText], ["over", `${p} 元`]);
  assert.equal(one(200000).text, `0050 跌到 ${p} 元時，股票全部賣掉加上現金也還不清信貸，標準是 55 元以下`);
  assert.match(gapText(w, one(200000), E), /^還差 NT\$/);
  assert.equal(one(200000 + crash(w, 0.45).left - 1).state, "ok"); // 補上差的錢就剛好到標準
  assert.equal(one(100000).nowText, "不會");
  assert.deepEqual([one(300001).state, one(300001).nowText], ["over", "現在就還不清"]);
  // 只剩一點點淨資產：是「一跌就倒欠」，不是「現在就倒欠」（審查）
  assert.match(one(299000).nowText, /^\d+ 元$/);
  // 缺價、讀不到 0050：先不比；但現金就夠還清的，不用等股價（審查）
  assert.equal(one(200000, 100000, [h[0], { ...h[1], close: null }]).state, "wait");
  assert.equal(one(200000, 100000, h, null).nowText, "0050 股價載入失敗");
  assert.deepEqual(warnings({ holdings: h, data: d(200000), target: null }), []); // 舊後端沒有最高點：不多亮一個紅點
  assert.equal(one(90000, 100000, [h[0], { ...h[1], close: null }]).nowText, "不會");
  assert.equal(one(50000, 0, []).nowText, "現在就還不清"); // 沒有股票也沒有現金
});

test("再跌也不會改變「還不清的價格」：不會越跌越難看（審查：以前那種等於叫人低點賣）", () => {
  const h = H.slice(0, 2), d = { ...D, cash: [D.cash[0]], loans: [{ ...D.loans[0], left: 200000 }] };
  const at = (x) => { const hs = [{ ...h[0], close: 100 * (1 - x) }, { ...h[1], close: 50 * remain(2, x) }]; return (1 - bust(wealth(hs, d))) * 100 * (1 - x); };
  for (const x of [0.05, 0.1, 0.2]) assert.ok(Math.abs(at(x) - at(0)) < 0.01, `${x} ${at(x)}`);
});

test("正二加反向：淨資產跌了又漲，中間不夠還也要抓到；沒信貸的不列", () => {
  const x = (id, close) => ({ stock_id: id, market: "tw", shares: 1000, close });
  const w = wealth([x("00631L", 1000), x("00632R", 960)], { ...D, cash: [], loans: [{ ...D.loans[0], left: 1900000 }] });
  assert.ok(bust(w) > 0 && bust(w) < 0.5);
  assert.deepEqual(lines(wealth(H, { ...D, loans: [] }), {}, E), []);
  assert.deepEqual(lines(wealth([], { ...D, cash: [], loans: [] }), {}, E), []);
});

test("每月收支：沒有薪水能撐幾個月、每月剩多少、照剩的存多久；美元照匯率", () => {
  const budget = { pay: 30000, costs: [{ name: "房租", ccy: "TWD", amount: 8000 }, { name: "訂閱", ccy: "USD", amount: 100 }] };
  const d = { ...D, cash: [D.cash[0]], loans: [{ ...D.loans[0], left: 200000, monthly: 9000 }], budget }, w = wealth(H, d); // 8,000＋3,000＋信貸 9,000＝2 萬
  assert.deepEqual([w.living, w.spend, w.spare, w.last], [11000, 20000, 10000, 5]);
  const row = (x, set = {}) => lines(wealth(H, x), set, E)[0], low = { ...d, cash: [{ ...D.cash[0], amount: 35000 }] };
  assert.deepEqual([row(d).name, row(d).nowText, row(d).limit, row(d).state], ["現金夠付幾個月生活費和信貸", "5 個月", 3, "ok"]);
  assert.equal(row(low).text, "現金只夠付 1.8 個月的生活費和信貸，低於標準 3 個月");
  assert.equal(gapText(wealth(H, low), row(low), E), "還差 NT$25,000，照每月結餘大約要 3 個月");
  const poor = { ...low, budget: { ...budget, pay: 20000 } };
  assert.equal(gapText(wealth(H, poor), row(poor), E), "還差 NT$25,000，但目前每月沒有結餘");
  assert.equal(gapText(wealth(H, { ...low, budget: { costs: budget.costs } }), row(low), E), "還差 NT$25,000"); // 沒填薪水就不估
  assert.equal(row(low, { months_min: 1 }).state, "ok");
  // 花費沒填：照舊只看信貸，不當成 0；美元讀不到匯率：先不比
  assert.deepEqual([row({ ...low, budget: { pay: 1, costs: null } }).name, wealth(H, { ...low, budget: null }).spare], ["現金夠繳幾個月信貸", null]);
  assert.equal(row({ ...low, fx: null }).nowText, "美元匯率載入失敗");
  // 沒有信貸也看得到能撐幾個月；沒有信貸也沒有花費就不列
  assert.equal(row({ ...low, loans: [] }).name, "現金夠付幾個月生活費和信貸");
  assert.deepEqual(lines(wealth(H, { ...low, loans: [], budget: { pay: 1, costs: [] } }), {}, E), []);
  // 花費是空的或全是 0：當成沒填，還是用只看信貸的那條
  for (const costs of [[], [{ name: "保險", ccy: "TWD", amount: 0 }]]) assert.equal(row({ ...low, budget: { pay: 1, costs } }).name, "現金夠繳幾個月信貸");
  // 信貸快還完：只算到還清為止
  const end = { ...low, cash: [{ ...low.cash[0], ccy: "TWD", amount: 65000 }], loans: [{ ...low.loans[0], left: 5000, monthly: 18000 }], budget: { pay: 1, costs: [{ name: "a", ccy: "TWD", amount: 20000 }] } };
  assert.deepEqual([wealth(H, end).last, row(end).state], [3, "ok"]);
  assert.equal(gapText(wealth(H, { ...end, cash: [{ ...end.cash[0], amount: 45000 }], budget: { costs: end.budget.costs } }), row({ ...end, cash: [{ ...end.cash[0], amount: 45000 }] }), E), "還差 NT$20,000");
});

test("還沒填、讀不到匯率、沒填月付：不比，也說缺什麼", () => {
  const st = (d) => lines(wealth(H, { ...D, ...d }), {}, E).map((l) => l.state);
  assert.deepEqual(st({ cash: null, loans: null }), ["wait", "wait"]);
  assert.deepEqual(st({ loans: null }), ["wait", "wait"]);
  assert.deepEqual(st({ fx: null }), ["wait", "wait"]);
  assert.match(missingText(wealth(H, { ...D, fx: null })), /美元匯率載入失敗/);
  assert.deepEqual(st({ loans: [] }), []);
  assert.equal(st({ loans: [{ ...D.loans[0], left: 200000, monthly: null }] })[0], "wait");
  assert.match(missingText(wealth([{ stock_id: "1199", market: "tw", shares: 1, close: null }], D)), /1199 尚無收盤價/);
});

test("負債比資產多：有設上限就提醒，不會除出怪數字", () => {
  const w = wealth(H, { ...D, loans: [{ ...D.loans[0], left: 900000 }] });
  assert.equal(w.ratio, null);
  assert.deepEqual(lines(w, { exposure_max: 500 }, E).slice(1).map((l) => l.state), ["over", "over"]);
});

test("跟 ETF 轉換策略比：只講事實；兩檔都有時不說一致；剛換的那天說日期", () => {
  const [a, b] = H, day = "2026-01-05", st = (h, t) => ruleMatch(h, t).state;
  assert.deepEqual([st([a, b], "0050"), st([a], "0050"), st([a], "00631L"), st([b], "00631L"), st([a, b], "00631L"), st([], "0050"), st([a], null)],
    ["off", "ok", "off", "ok", "both", "na", "wait"]);
  assert.deepEqual([ruleMatch([a, b], "00631L").mine, ruleMatch([a, b], "00631L").text], ["0050、00631L", ""]); // 兩檔都有、規則拿正二：規則沒說各放多少，不說一致也不說不一致
  const all = warnings({ holdings: H, data: { ...D, lines: { exposure_max: 100 } }, target: "0050", date: day });
  assert.deepEqual(all.map((x) => x.key), ["line-exposure_max", "rule-off"]);
  assert.equal(all[1].to, undefined); // 點過去的持倉頁沒有一個字講這件事，所以不做成連結
  assert.equal(all[1].text, "加權指數跌破 200 日線 2% 以上，ETF 轉換策略目前持有 0050，你還持有正2（00631L）");
  assert.match(warnings({ holdings: H, data: null, target: "0050", date: day, flip: true })[0].text, /加權指數 (2026\/)?1\/5 跌破 200 日線 2% 以上，ETF 轉換策略改為持有 0050/);
  assert.doesNotMatch(JSON.stringify(all), /買|賣|換成|轉換為|應該|建議/);
  assert.deepEqual(warnings({ holdings: H, data: null, target: "00631L" }), []); // 金額讀不到：只比規則
});

test("有股票沒算進去：不能說有到標準，要說這次沒算（審查：以前變成假的安全）", () => {
  const h = [H[0], { ...H[1], close: null }], d = { ...D, lines: {}, cash: [D.cash[0]], loans: [{ ...D.loans[0], left: 200000 }] };
  assert.deepEqual(lines(wealth(h, d), {}, E).map((l) => l.state), ["ok", "wait"]);
  assert.equal(warnings({ holdings: h, data: d, target: "0050", etf: E })[0].text, "風險檢查有 1 項無法計算：00631L 尚無收盤價");
  assert.deepEqual(lines(wealth([H[0], { ...H[1], split: { up: 22 } }], d), {}, E).map((l) => l.state), ["ok", "wait"]);
});

test("股票缺價不影響「現金夠付幾個月」；美元現金沒匯率才影響", () => {
  const h = [{ ...H[0], close: null }], loans = [{ ...D.loans[0], left: 900000, monthly: 20000 }], cash = [D.cash[0]];
  assert.deepEqual(lines(wealth(h, { ...D, loans, cash }), {}).map((l) => l.state), ["over", "wait"]);
  assert.equal(lines(wealth(H, { ...D, loans, cash, fx: null }), {})[0].state, "over"); // 只有美股缺匯率
  assert.equal(lines(wealth(H, { ...D, loans, fx: null }), {})[0].state, "wait");
});

test("現金夠把信貸全部還清：不用比幾個月", () => {
  const l = lines(wealth(H, { ...D, loans: [{ ...D.loans[0], left: 10000, monthly: 20000 }] }), { months_min: 12 })[0];
  assert.deepEqual([l.state, l.nowText], ["ok", "夠全部還清"]);
  assert.equal(lines(wealth(H, { ...D, loans: [{ ...D.loans[0], left: 10000, monthly: null }] }), { months_min: 12 })[0].state, "ok");
});

test("金額是舊的：超過一個月，或之後又記過買賣", () => {
  assert.equal(staleText(D, "2026-02-05"), "");
  assert.match(staleText(D, "2026-02-06"), /部分現金餘額是 (2026\/)?1\/5 填的，請更新；部分貸款餘額是 (2026\/)?1\/5 填的，還沒扣掉之後的還款，請更新/);
  const ask = (stocks) => ({ ...D, lines: {}, unsettled: { day: "2026-01-05", stocks, upto: "x" } });
  assert.match(askText(ask(["0050", "2330"])), /1\/5 有 0050、2330 的買賣紀錄，現金餘額更新了嗎？/);
  assert.match(askText({ unsettled: { ...ask(["0050"]).unsettled, due: "2026-01-07" } }), /交割款可能 1\/7 才扣款或入帳/);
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
  assert.equal(bankProblem(" "), "必填");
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

test("讀不到現金和信貸時，不能說今天沒有提醒", async () => {
  const { todayTodo } = await import("../src/site.js");
  assert.equal(todayTodo({ riskUnread: true }).headline, "現金和信貸載入失敗，這次沒有風險檢查");
  assert.match(read("views/TodayView.vue"), /riskUnread: mineFailed\.value/);
  assert.match(read("todo.js"), /riskUnread:/);
});

test("存到一半斷線再按一次：網站上已經有了就不再記一筆", () => {
  const v = read("views/MoneyView.vue"), put = v.slice(v.indexOf("async function put("), v.indexOf("function open("));
  assert.match(put, /sameData\(data\.value\[k\], change\[k\]\)\)\) return "";/);
  assert.ok(put.indexOf("fill(was)") < put.indexOf("sameData"));
});


test("信貸照每月還款估：滿一個月算一次，沒利率、沒月付、不滿一個月不估", () => {
  const c = { left: 100000, rate: 12, monthly: 11000, on: "2026-01-15" };
  assert.equal(loanGuess(c, "2026-02-14"), null);
  assert.equal(loanGuess(c, "2026-02-15"), 90000);
  assert.equal(loanGuess(c, "2026-03-20"), 79900);
  assert.equal(loanGuess(c, "2028-01-01"), 0);
  assert.equal(loanGuess({ ...c, rate: null }, "2026-05-01"), null);
  assert.equal(loanGuess({ ...c, monthly: 500 }, "2026-05-01"), null); // 月付比利息少：越還越多，不估
});

test("淨資產走勢：缺資料、賣了股票現金沒改的那天不記", () => {
  const row = (h, d, today = "2026-01-06") => dayRow(wealth(h, d), d, today);
  assert.deepEqual(row(H, D).row, { tw: 200000, us: 30000, cash: 130000, debt: 60000, exposure: 390000 });
  assert.equal(netOf(row(H, D).row), wealth(H, D).net);
  assert.match(row(H, { ...D, loans: null }).why, /^填寫現金和信貸後才會開始記錄$/);
  assert.match(row(H, { ...D, fx: null }).why, /匯率/);
  assert.match(row([{ ...H[0], close: null }], D).why, /收盤價/);
  assert.match(row(H, { ...D, unsettled: { day: on, stocks: ["0050"], upto: "x" } }).why, /請先確認現金餘額已更新$/); // 同一天也不記
});

test("淨資產走勢：沒記的日子留空，跟大約一個月前比，分得出是哪一塊", () => {
  const x = (day, tw, cash, debt) => ({ day, tw, us: 0, cash, debt, exposure: tw });
  const days = [x("2026-01-01", 100, 50, 80), x("2026-01-04", 120, 50, 80), x("2026-02-05", 130, 40, 70)];
  const s = series(days.slice(0, 2));
  assert.deepEqual(s.dates, ["2026-01-01", "2026-01-02", "2026-01-03", "2026-01-04"]);
  assert.deepEqual(s.v, [70, null, null, 90]);
  const c = changeText(days);
  assert.equal(c.net, 10);
  assert.match(c.head, /比 1\/4 增加 NT\$10$/);
  assert.equal(c.parts, "股票 +NT$10、現金 −NT$10、信貸 −NT$10");
  assert.equal(changeText(days.slice(0, 1)), null);
  assert.match(changeText(days.slice(0, 2)).head, /比 1\/1 增加 NT\$20/);
  assert.match(changeText(days, "2026-02-09").head, /^2\/5 比 1\/4 增加/);
  assert.deepEqual(series([]).v, []);
});

test("風險檢查：沒算生活費、不會倒欠不等於不痛、更深的年份都有寫；不叫人買賣", () => {
  assert.equal(MONTHS, 6);
  const v = read("views/MoneyView.vue"), how = v.slice(v.indexOf("計算方式"), v.indexOf("改標準"));
  for (const x of ["不含生活費", "淨資產還是會大幅減少", "2008 年", "1990 年", "可能有 6、7 個百分點的誤差", "非買賣建議"]) assert.ok(how.includes(x), x);
  assert.doesNotMatch(how, /(?<!非買賣)建議|應該|該賣|該買|安全/);
  assert.equal(etfOf(null), null);
  assert.equal(etfOf({ core: { prices: { "0050": 100 } } }), null); // 舊後端沒有最高點
});


test("還沒填現金和信貸的人，不每天提醒他來填；填了一半才說缺什麼", () => {
  const go = (d) => warnings({ holdings: [H[0]], data: { ...D, lines: {}, ...d }, target: "0050" }).map((x) => x.text);
  assert.deepEqual(go({ cash: null, loans: null }), []);
  assert.match(go({ loans: null })[0], /風險檢查有 2 項無法計算：請先填寫信貸/);
});

test("變化圖：畫面上是上次存的舊數字、後端還在睡時不記；同樣的數字不重送", async () => {
  const { live } = await import("../src/api.js"), { noteDay } = await import("../src/moneystore.js");
  const real = globalThis.fetch, got = [];
  globalThis.fetch = async (url, o) => { got.push([o.method, String(url)]); return new Response("{\"days\":[]}", { status: 200, headers: { "content-type": "application/json" } }); };
  try {
    const d = { ...D, unsettled: null };
    live.savedAt = 1; await noteDay(H, d);
    live.savedAt = null; live.waking = true; await noteDay(H, d);
    assert.deepEqual(got, []);
    live.waking = false; await noteDay(H, d); await noteDay(H, d);
    assert.deepEqual(got, [["PUT", "/api/money/log"]]);
    await noteDay(H, { ...d, unsettled: { day: on, stocks: ["0050"], upto: "x" } });
    assert.equal(got.length, 1);
  } finally { globalThis.fetch = real; live.savedAt = null; live.waking = false; }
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

test("有信貸、規則轉積極：全部換正二會太早還不清才多說一句；沒信貸、離得遠不說", () => {
  const h = [H[0]], go = (loans, etf = E) => warnings({ holdings: h, data: { ...D, cash: [], lines: {}, loans }, target: "00631L", etf }).find((x) => x.key === "rule-off").text;
  const L = (left) => [{ ...D.loans[0], left }], w = wealth(h, { ...D, cash: [], loans: L(50000) });
  const p = Math.ceil(100 * (1 - bust(allTwice(w))));
  assert.ok(p > 55 && go(L(50000)).endsWith(`。你有信貸，如果全部改成正2，0050 跌到 ${p} 元就會還不清信貸，標準是 55 元以下`));
  for (const t of [go([]), go(L(5000)), go(L(50000), null), go(L(200000))]) assert.doesNotMatch(t, /你有信貸/);
  assert.doesNotMatch(go(L(50000)), /建議|應該|該賣|該買/);
});

test("資產頁：你改過的寫你改的；0050 或正二不在風險檢查裡（使用者 12/29）", () => {
  const v = read("views/MoneyView.vue");
  assert.match(v, /<h2>風險檢查<\/h2>/);
  assert.match(v, /l\.mine \? "（自訂）"/);
  assert.doesNotMatch(v, /0050 或正[二2]/);
});

test("資產頁：信貸和台股、現金一樣是一格，不寫成一句「扣掉信貸」；分批的欄位名稱只寫一次（使用者 12/27）", () => {
  const v = read("views/MoneyView.vue"), html = v.slice(0, v.indexOf("<script setup>")).replace(/<!--[\s\S]*?-->/g, "");
  assert.doesNotMatch(html, /扣[掉除]信貸|填寫?的</);
  assert.match(v, /\["debt", "信貸", -x\.debt, x\.loansKnown\]/);
  for (const t of ["餘額", "月付金", "利率", "到期日"]) assert.equal(html.split(`<span>${t}</span>`).length, 2, t);
});
