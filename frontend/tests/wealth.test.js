// 資產頁（wealth.js）：淨資產、實際曝險、大跌試算、風險線、和規則比。金額都是編的整數
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { askText, bankProblem, crash, isOld, lineMeans, lines, loanGuess, missingText, parseMonth, parts, pctText, planLines, planWhy, roomText, ruleMatch, sameData, staleText, wan, warnings, wealth } from "../src/wealth.js";
import { changeText, dayRow, netOf, series } from "../src/wealthlog.js";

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
  assert.deepEqual(t, ["如果大盤跌 10%，淨資產大約少 19.5%，超過你改的上限 12%", "現金占總資產 36.1%，低於你改的 40%", "現金夠付 26 個月的信貸，低於你改的 30 個月"]);
  assert.equal(lineMeans(120), "押到 120%：大盤跌 30%，淨資產大約少 36%");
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
  assert.match(l.text, /淨資產是負的，還有 NT\$390,000 跟著大盤漲跌，超過你改的上限 500%/);
  assert.equal(crash(w, 0.1).share, null);
});

test("跟 ETF 換檔規則比：只講事實；兩檔都有時不說一致；剛換的那天說日期", () => {
  const [a, b] = H, day = "2026-01-05", st = (h, t) => ruleMatch(h, t).state;
  assert.deepEqual([st([a, b], "0050"), st([a], "0050"), st([a], "00631L"), st([b], "00631L"), st([a, b], "00631L"), st([], "0050"), st([a], null)],
    ["off", "ok", "off", "ok", "both", "na", "wait"]);
  assert.deepEqual([ruleMatch([a, b], "00631L").mine, ruleMatch([a, b], "00631L").text], ["0050、00631L", ""]); // 兩檔都有、規則拿正二：規則沒說各放多少，不說一致也不說不一致
  const all = warnings({ holdings: H, data: { ...D, lines: { exposure_max: 100 } }, target: "0050", date: day });
  assert.deepEqual(all.map((x) => x.key), ["line-exposure_max", "rule-off"]);
  assert.equal(all[1].to, "/holdings"); // 資產頁不列這條了（使用者 12/29「第三條拿掉」），點過去要看得到 00631L
  assert.equal(all[1].text, "加權指數跌破 200 日線 2% 以上，ETF 規則現在只拿 0050，你還有 00631L");
  assert.match(warnings({ holdings: H, data: null, target: "0050", date: day, flip: true })[0].text, /加權指數 (2026\/)?1\/5 跌破 200 日線 2% 以上，ETF 規則改成只拿 0050/);
  assert.doesNotMatch(JSON.stringify(all), /買|賣|換成|應該|建議/);
  assert.deepEqual(warnings({ holdings: H, data: null, target: "00631L" }), []); // 金額讀不到：只比規則
});

test("有股票沒算進去：不能說在線內，設了線的要說這次沒比（審查：以前變成假的安全）", () => {
  const h = [H[0], { ...H[1], close: null }], d = { ...D, lines: { exposure_max: 150, cash_min: 10 } };
  assert.deepEqual(lines(wealth(h, d), d.lines).map((l) => l.state), ["wait", "wait", "unset"]);
  const w = warnings({ holdings: h, data: d, target: "0050" });
  assert.equal(w[0].text, "2 條風險線這次沒比：00631L 還沒有收盤價，先不比");
  assert.deepEqual(lines(wealth([H[0], { ...H[1], split: { up: 22 } }], d), d.lines).map((l) => l.state), ["wait", "wait", "unset"]);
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

test("離風險線多遠：會超過的那個百分比，真的照大跌試算算回來要超過、少一點就還在線內", () => {
  const d = { ...D, loans: [{ ...D.loans[0], left: 160000 }] }, w = wealth(H, d); // 曝險 195%
  const room = (set, ww = w) => Object.fromEntries(lines(ww, set).map((l) => [l.key, roomText(ww, l)]));
  const t = room({ exposure_max: 200, cash_min: 30, months_min: 20 });
  const k = Number(/再跌大約 (\d+)%，就會超過/.exec(t.exposure_max)[1]);
  const at = (x) => { const hs = H.map((h) => ({ ...h, close: h.close * Math.max(0, 1 - ({ "00631L": 2, TQQQ: 3 }[h.stock_id] || 1) * x) })); return wealth(hs, d).ratio * 100; };
  assert.ok(at(k / 100) > 200 && at((k - 1) / 100) <= 200.06, `${k}`);
  assert.match(t.cash_min, /再漲大約 \d+%，就會不夠/);
  assert.equal(t.months_min, "");
  assert.deepEqual(room({ exposure_max: 120, cash_min: 40, months_min: 30 }), { exposure_max: "比上限多 NT$150,000", cash_min: "還差 NT$14,000", months_min: "還差 NT$20,000" });
  assert.deepEqual(room({}), { exposure_max: "", cash_min: "", months_min: "" });
  assert.equal(room({ exposure_max: 900 }).exposure_max, "大盤跌 50% 也不會碰到上限，但淨資產大約少 90%");
  for (const x of Object.values(room({ exposure_max: 120 }))) assert.doesNotMatch(x, /建議|應該|該賣|該買/);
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

test("淨資產的變化：缺資料、賣了股票現金沒改的那天不記", () => {
  const row = (h, d, today = "2026-01-06") => dayRow(wealth(h, d), d, today);
  assert.deepEqual(row(H, D).row, { tw: 200000, us: 30000, cash: 130000, debt: 60000, exposure: 390000 });
  assert.equal(netOf(row(H, D).row), wealth(H, D).net);
  assert.match(row(H, { ...D, loans: null }).why, /都填了/);
  assert.match(row(H, { ...D, fx: null }).why, /匯率/);
  assert.match(row([{ ...H[0], close: null }], D).why, /收盤價/);
  assert.match(row(H, { ...D, unsettled: { day: on, stocks: ["0050"], upto: "x" } }).why, /還沒說現金改好了/); // 同一天也不記
});

test("淨資產的變化：沒記的日子留空，跟大約一個月前比，分得出是哪一塊", () => {
  const x = (day, tw, cash, debt) => ({ day, tw, us: 0, cash, debt, exposure: tw });
  const days = [x("2026-01-01", 100, 50, 80), x("2026-01-04", 120, 50, 80), x("2026-02-05", 130, 40, 70)];
  const s = series(days.slice(0, 2));
  assert.deepEqual(s.dates, ["2026-01-01", "2026-01-02", "2026-01-03", "2026-01-04"]);
  assert.deepEqual(s.v, [70, null, null, 90]);
  const c = changeText(days);
  assert.equal(c.net, 10);
  assert.match(c.head, /1\/4 多 NT\$10$/);
  assert.equal(c.parts, "股票 +NT$10、現金 −NT$10、信貸少欠 NT$10");
  assert.equal(changeText(days.slice(0, 1)), null);
  assert.match(changeText(days.slice(0, 2)).head, /1\/1 多 NT\$20/);
  assert.match(changeText(days, "2026-02-09").head, /^2\/5 比 1\/4 多/);
  assert.deepEqual(series([]).v, []);
});

test("風險線照策略訂：保守 100%、積極 150%，剛換那天還用換之前的；付信貸 6 個月；現金占比不訂", () => {
  const d = { ...D, lines: {} }, w = wealth(H, d), at = (t, flip) => lines(w, {}, planLines(t, flip));
  assert.deepEqual(at("0050").map((l) => [l.limit, l.state, l.mine]), [[100, "over", false], [null, "unset", false], [6, "ok", false]]);
  assert.deepEqual(at("00631L").map((l) => [l.limit, l.state]), [[150, "ok"], [null, "unset"], [6, "ok"]]);
  assert.equal(at("0050", true)[0].limit, 150);
  assert.match(planWhy("exposure_max", "0050", planLines("0050", true))[0], /下一個交易日上限再改成 100%/);
  assert.equal(at("0050")[0].text, "如果大盤跌 10%，淨資產大約少 13%，超過暫定的上限 10%");
  assert.deepEqual(at(null).map((l) => l.state), ["wait", "unset", "ok"]); // 讀不到規則：不拿舊的來比
  assert.match(at(null)[0].nowText, /讀不到 ETF 換檔規則/);
  // 你自己改過的優先
  const own = lines(w, { exposure_max: 140, cash_min: 10 }, planLines("0050"));
  assert.deepEqual(own.map((l) => [l.limit, l.mine, l.state]), [[140, true, "ok"], [10, true, "ok"], [6, false, "ok"]]);
  assert.match(roomText(w, at("00631L")[0]), /^$|規則沒換的話|但淨資產大約少/);
});

test("風險線的理由：數字和研究結果一樣，不寫保證、不叫人買賣", () => {
  const p = JSON.parse(readFileSync(new URL("../../results/allocations.json", import.meta.url), "utf-8")).plans, t = (x) => (Math.abs(x) * 100).toFixed(1);
  const all = ["0050", "00631L", null].flatMap((k) => ["exposure_max", "cash_min", "months_min"].flatMap((n) => [...planWhy(n, k, planLines(k)), ...planWhy(n, k, planLines(k, false, true))])).join("");
  for (const x of [p.half.all.cagr, p.half.all.max_drawdown, p.all.all.cagr, p.all.all.max_drawdown]) assert.ok(all.includes(`${t(x)}%`), t(x));
  for (const x of ["64.7%", "55.8%", "60.6%", "84%", "大約 70%", "38 個月", "2008", "每個月調回一次", "39.8%", "借錢買 0050"]) assert.ok(all.includes(x), x);
  assert.match(all, /不保證以後/);
  assert.doesNotMatch(all, /建議|應該|該賣|該買|要賣|要買|安全/);
});

test("還沒填現金和信貸的人，不每天提醒他來填；填了一半才說缺什麼", () => {
  const go = (d) => warnings({ holdings: [H[0]], data: { ...D, lines: {}, ...d }, target: "0050" }).map((x) => x.text);
  assert.deepEqual(go({ cash: null, loans: null }), []);
  assert.match(go({ loans: null })[0], /2 條風險線這次沒比：先填信貸/);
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

test("有信貸：規則積極、讀不到規則時上限也是 100%；還清了、沒有信貸才是 150%", () => {
  const cap = (loans, target, flip) => { const w = wealth(H, { ...D, loans }); return lines(w, {}, planLines(target, flip, w.owes))[0]; };
  for (const [t, f] of [["00631L", false], ["0050", true], ["0050", false], [null, false]]) assert.deepEqual([cap(D.loans, t, f).limit, cap(D.loans, t, f).state], [100, "over"]);
  assert.equal(cap([], "00631L").limit, 150);
  assert.equal(cap([{ ...D.loans[0], left: 0 }], "00631L").limit, 150);
  assert.match(planWhy("exposure_max", "00631L", planLines("00631L", false, true))[0], /你有信貸，所以先用 100%/);
  assert.match(warnings({ holdings: H, data: { ...D, lines: {} }, target: "00631L" }).map((x) => x.text).join(), /超過暫定的上限 10%/);
});

test("資產頁：照策略的數字要寫暫定、你改過的寫你改的；風險線、提醒都有把信貸算進去", () => {
  const v = read("views/MoneyView.vue");
  assert.match(v, /<h2>風險線（暫定）<\/h2>/);
  assert.match(v, /l\.mine \? "（你改的）"/);
  assert.match(v, /planLines\(target\.value, flip\.value, w\.value\.owes\)/);
});

test("資產頁：信貸和台股、現金一樣是一格，不寫成一句「扣掉信貸」；分批的欄位名稱只寫一次（使用者 12/27）", () => {
  const v = read("views/MoneyView.vue"), html = v.slice(0, v.indexOf("<script setup>")).replace(/<!--[\s\S]*?-->/g, "");
  assert.doesNotMatch(html, /扣掉信貸|填的</);
  assert.match(v, /\["debt", "信貸", -x\.debt, x\.loansKnown\]/);
  for (const t of ["還剩", "每月還", "年利率", "還到"]) assert.equal(html.split(`<span>${t}</span>`).length, 2, t);
});
