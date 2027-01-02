// 隔日沖自己一頁：一天一張、三版排在一起；還沒更新、賣不掉、不買、漏記要分得出來，一版讀不到其他版照常
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import * as O from "../src/overnight.js";

const view = readFileSync(new URL("../src/views/OvernightView.vue", import.meta.url), "utf-8");
const detail = readFileSync(new URL("../src/components/OvernightDetail.vue", import.meta.url), "utf-8");
const run = { state: "running", start_on: "2027-01-04", name: "隔日沖", main: { return: 0.05, avg_net: 0.001, curve: [{ date: "2027-01-04", ret: 0 }, { date: "2027-01-05", ret: 0.05 }] },
  hold0050: { return: 0.02, curve: [{ date: "2027-01-04", ret: 0 }, { date: "2027-01-05", ret: 0.02 }] }, compare: [{ id: "slip2", name: "每邊多差 0.1%", avg_net: -0.001, return: 0.01 }] };

test("一版的累計：同樣本金乘報酬，比 0050 減同一天開始的 0050，一直標著測試中", () => {
  const r = O.overnightRow(run, 1e6);
  assert.equal(Math.round(r.pnl), 50000);
  assert.ok(Math.abs(r.vs - 0.03) < 1e-12);
  assert.deepEqual([r.tag, r.started_on, r.waiting], ["測試中", "2027-01-04", false]);
  assert.equal(O.overnightRow({ ...run, state: "failed" }, 1e6).tag, "未通過");
  assert.equal(O.overnightRow({ ...run, state: "stopped" }, 1e6).tag, "已停止");
  assert.equal(O.overnightRow({ ...run, state: "passed" }, 1e6).tag, "通過");
  assert.equal(O.overnightRow({ ...run, state: "unclear" }, 1e6).tag, "筆數不足");
  const w = O.overnightRow({ ...run, state: "waiting", start_on: null }, 1e6);
  assert.deepEqual([w.waiting, w.pnl, w.return, w.vs, w.tag], [true, null, null, null, "測試中"]);
  const none = O.overnightRow({ ...run, main: { return: null }, hold0050: { return: null } }, 1e6); // 剛開始、還沒有賣完的
  assert.deepEqual([none.waiting, none.pnl, none.vs], [false, null, null]);
});

// 假資料：12/28 開始，12/31 是交易日、1/1 休市
const r = (date, status, x = {}) => ({ date, status, stock_id: null, buy: null, sell_date: null, sell: null, net: null, ...x });
const buy = (date, id, x = {}) => r(date, "bought", { stock_id: id, name: `假${id}`, buy: 100, ...x });
const one = (rows, x = {}) => ({ state: "running", start_on: "2026-12-28", data_date: "2026-12-30", rows, main: { closed: rows.filter((y) => y.net != null).length, return: -0.03, curve: [{ date: "2026-12-28", ret: 0 }, { date: "2026-12-29", ret: -0.01 }, { date: "2026-12-30", ret: -0.03 }] },
  hold0050: { curve: [{ date: "2026-12-28", ret: 0 }, { date: "2026-12-29", ret: 0.01 }, { date: "2026-12-30", ret: 0.02 }] }, ...x });
const sold1 = buy("2026-12-28", "9901", { sell_date: "2026-12-29", sell: 99, net: -0.01 });

test("早上賣：賣掉的有價錢和賺賠；賣不掉、尚未更新、無賣出分得出來", () => {
  const o = one([buy("2026-12-30", "9903"), buy("2026-12-29", "9902", { sell_date: "2026-12-30", sell: 98, net: -0.02 }), sold1]);
  const s = O.soldOn(o, "2026-12-30", "2026-12-29");
  assert.deepEqual([s.kind, s.stock_id, s.buy, s.sell, s.net, s.note], ["sold", "9902", 100, 98, -0.02, ""]);
  assert.equal(O.soldOn(o, "2026-12-28", "").text, "沒有賣出"); // 第一天
  assert.deepEqual([O.soldOn(o, "2026-12-31", "2026-12-30")].map((x) => [x.kind, x.stock_id, x.text]), [["wait", "9903", "尚未更新"]]); // 晚上才記
  const stuck = one([r("2026-12-30", "held"), buy("2026-12-29", "9902"), sold1]);
  assert.deepEqual([O.soldOn(stuck, "2026-12-30", "2026-12-29")].map((x) => [x.kind, x.stock_id, x.text]), [["held", "9902", "賣不掉，繼續持有"]]);
  assert.equal(O.soldOn(one([r("2026-12-30", "missed", { reason: "沒有在期限前跑完" }), buy("2026-12-29", "9902")]), "2026-12-30", "2026-12-29").text, "賣出結果還沒確認");
  assert.equal(O.soldOn(one([r("2026-12-30", "none"), r("2026-12-29", "none")]), "2026-12-30", "2026-12-29").text, "沒有賣出");
  const late = one([r("2026-12-29", "held"), buy("2026-12-28", "9901", { sell_date: "2026-12-30", sell: 90, net: -0.1, sell_at: "forced" })]);
  assert.equal(O.soldOn(late, "2026-12-30", "2026-12-29").note, "12/28 買進，賣不掉，以 9 折計價");
  assert.equal(O.soldOn(one([sold1], { data_date: "2026-12-29" }), "2026-12-30", "2026-12-29").text, "尚未更新"); // 前一天的也還沒記到
  const shut = one([r("2026-12-30", "held"), buy("2026-12-29", "9902", { sell_date: "2026-12-30", sell: 91, net: -0.09, sell_at: "close" })]); // 開盤跌停、收盤才賣掉
  assert.equal(O.soldOn(shut, "2026-12-30", "2026-12-29").note, "開盤未成交，收盤賣出");
});

test("下午買：買了、不買、沒買到、沒跑成、尚未更新各有自己的字；灰色的理由只有 AI 版那天自己寫的", () => {
  const on = (row, id = O.ID, x) => O.boughtOn(one(row ? [row] : [], x), "2026-12-30", id);
  assert.deepEqual([on(buy("2026-12-30", "9901"))].map((b) => [b.kind, b.stock_id, b.buy, b.why]), [["buy", "9901", 100, ""]]);
  for (const row of [r("2026-12-30", "none"), r("2026-12-30", "held", { reason: "前一檔尚未賣出" })]) assert.deepEqual([on(row)].map((b) => [b.text, b.why]), [["不進場", ""]]);
  assert.deepEqual([on(r("2026-12-30", "none", { ai: { why: "太亂" } }), O.AI)].map((b) => [b.text, b.why]), [["不進場", "太亂"]]);
  assert.equal(on(buy("2026-12-30", "9901", { ai: { why: "有題材" } }), O.AI).why, "有題材");
  assert.deepEqual([on(r("2026-12-30", "not_filled", { stock_id: "9901" }))].map((b) => [b.stock_id, b.text, b.buy]), [["9901", "未成交", null]]);
  assert.deepEqual([on(r("2026-12-30", "missed", { reason: "盤中資料載入失敗" }))].map((b) => [b.kind, b.text, b.why]), [["missed", "計算失敗，未買進", undefined]]);
  assert.deepEqual([O.ID, O.AI].map((id) => O.boughtOn(one([]), "2026-12-30", id, true).text), ["計算失敗，未買進", "尚未更新"]); // 過了期限還沒有那一列
  assert.deepEqual([on(null)].map((b) => [b.kind, b.text]), [["wait", "尚未更新"]]);
  assert.equal(on(null, O.ID, { state: "stopped" }).text, "已停止");
  assert.equal(on(null, O.ID, { state: "waiting" }).text, "尚未開始");
  assert.equal(O.boughtOn(null, "2026-12-30", O.ID).text, "載入失敗");
});

test("走勢圖：三版和 0050 一張，看哪天就畫到哪天；投票版虛線，跟原版疊在一起也看得到", () => {
  const o = one([sold1]), list = [[O.ID, o], [O.VOTE, o], [O.AI, null]].map(([id, x]) => ({ id, name: id, o: x }));
  const s = O.boardSeries(list, "2026-12-30");
  assert.deepEqual(s.map((x) => [x.name, !!x.dashed, x.data.length]), [["0050", false, 3], [O.ID, false, 3], [O.VOTE, true, 3]]);
  assert.deepEqual(s[1].data.at(-1), { time: "2026-12-30", value: -3 });
  assert.equal(O.boardSeries(list, "2026-12-29")[1].data.length, 2);
  assert.deepEqual(O.boardSeries(list, "2026-12-28"), []); // 第一天只有一點，不畫
});

test("AI 版中午先有今天的決定：看得到，但不算記好了，一打開還是停在記好的那天", () => {
  const o = one([r("2026-12-31", "today", { stock_id: "9904", ai: { why: "有題材" } }), buy("2026-12-30", "9903")]);
  assert.deepEqual([O.boughtOn(o, "2026-12-31", O.AI)].map((b) => [b.kind, b.text, b.why]), [["today", "預計買進", "有題材"]]);
  assert.equal(O.soldOn(o, "2026-12-31", "2026-12-30").text, "尚未更新");
  assert.equal(O.lastBooked([o, null]), "2026-12-30");
  assert.deepEqual(O.boardDays([o, null]), ["2026-12-30", "2026-12-31"]);
  const many = one(Array.from({ length: 120 }, (_, i) => r(new Date(Date.UTC(2027, 5, 30 - i)).toISOString().slice(0, 10), "none")));
  assert.equal(O.boardDays([many, o]).length, 119); // 滿 120 天：最舊那天和更早的不列，前一筆已經看不到
});

test("累計：往回看就算到那天；還沒有賣出不寫 0；0050 同一天開始只列一列", () => {
  const o = one([buy("2026-12-30", "9903"), buy("2026-12-29", "9902", { sell_date: "2026-12-30", sell: 98, net: -0.02 }), sold1]);
  assert.deepEqual([O.totalOn(o, "2026-12-30")].map((t) => [t.sold, t.ret, t.base]), [[2, -0.03, 0.02]]);
  assert.deepEqual([O.totalOn(o, "2026-12-29")].map((t) => [t.sold, t.ret, t.base]), [[1, -0.01, 0.01]]);
  assert.deepEqual([O.totalOn(o, "2026-12-28")].map((t) => [t.text, t.ret]), [["還沒有賣出", null]]);
  const t = O.totalOn(o, "2026-12-30");
  assert.deepEqual(O.baseRows([t, t, { text: "讀不到" }]), [{ since: "2026-12-28", ret: 0.02, name: "0050" }]);
  assert.deepEqual(O.baseRows([t, { ...t, since: "2027-03-01", base: 0.01 }]).map((x) => x.name), ["0050（12/28 起）", "0050（3/1 起）"]);
});

test("最近一個交易日還沒記到要說；時間照台灣，休市不催", () => {
  const o = one([buy("2026-12-30", "9903")]), at = (t) => Date.parse(`${t}:00+08:00`), hol = ["2027-01-01"];
  const say = (t, x = o) => O.waitingText([x, null], at(t), hol);
  assert.deepEqual(say("2026-12-31T09:20"), { text: "12/31 預計 19:50 後更新", warn: false });
  assert.deepEqual(say("2026-12-31T20:30"), { text: "12/31 尚未更新，預計 22:20 前更新", warn: false });
  assert.deepEqual(say("2026-12-31T23:00"), { text: "12/31 尚未更新，1/4 09:00 前會再次更新", warn: true });
  assert.deepEqual(say("2027-01-02T12:00"), { text: "12/31 尚未更新，1/4 09:00 前會再次更新", warn: true });
  assert.deepEqual(say("2027-01-04T10:00"), { text: "12/31 更新失敗", warn: true });
  const done = one([buy("2026-12-31", "9904"), ...o.rows], { data_date: "2026-12-31" });
  for (const t of ["2026-12-31T21:00", "2027-01-02T12:00"]) assert.equal(say(t, done), null);
  assert.equal(O.waitingText([done, o], at("2026-12-31T23:00"), hol).text, "12/31 部分尚未更新，1/4 09:00 前會再次更新"); // 只有一版記好
  const half = { ...o, data_date: "2026-12-31" }; // 結算了前一檔，新的還沒挑
  assert.match(say("2026-12-31T23:00", half).text, /尚未更新/);
  assert.equal(say("2026-12-31T23:00", { ...o, state: "stopped" }), null);
  assert.deepEqual([O.tooLate("2026-12-31", at("2027-01-04T08:59"), hol), O.tooLate("2026-12-31", at("2027-01-04T09:00"), hol), O.stepDay("2027-01-04", -1, hol)], [false, true, "2026-12-31"]);
});

test("三版各自讀，一版壞了其他版照常；假錢寫在標題；模擬帳戶頁不再列這三版", () => {
  assert.match(view, /api\.get\(PATH\[id\]\)\.then\(.*\(\) => \[id, null\]\)/);
  for (const p of ["/overnight", "/overnight-vote", "/overnight-ai"]) assert.ok(view.includes(`: "${p}"`), p);
  assert.match(view, /<h1>隔日沖（模擬）<\/h1>/);
  const paper = readFileSync(new URL("../src/views/PaperView.vue", import.meta.url), "utf-8");
  assert.ok(!paper.includes("overnight.js") && paper.includes('to="/overnight"'));
});

test("一天一列：不買、買不到、漏記、前一檔沒賣掉都說出來；晚賣的寫哪天賣", () => {
  const rows = [
    { date: "2027-01-12", status: "bought", buy: 10, sell: null, sell_date: null },
    { date: "2027-01-11", status: "missed" }, { date: "2027-01-08", status: "none" },
    { date: "2027-01-07", status: "held" }, { date: "2027-01-06", status: "bought", buy: 10, sell: 11, sell_date: "2027-01-08", net: 0.09 },
    { date: "2027-01-05", status: "bought", buy: 10, sell: 11, sell_date: "2027-01-06", net: 0.09 }, { date: "2027-01-04", status: "not_filled", stock_id: "9901" },
  ];
  const x = O.overnightDays(rows);
  assert.deepEqual(x.map((r) => r.text), ["", "計算失敗，未買進", "沒有符合條件的股票", "前一檔尚未賣出，不進場", "", "", "鎖漲停，未成交"]);
  assert.deepEqual(x.map((r) => r.late), [false, false, false, false, true, false, false]);
  assert.deepEqual(O.overnightDays(null), []);
});

test("走勢線從開始日畫起、單位是 %；條件不同第一列是目前條件，實際做不到的那種不列", () => {
  const s = O.overnightSeries(run);
  assert.deepEqual(s.map((x) => [x.name, x.data[0].value, Math.round(x.data[1].value)]), [["0050", 0, 2], ["隔日沖原版", 0, 5]]);
  assert.deepEqual([2.5, 0, -0.001, -5].map(O.axisPct), ["+2.5%", "0%", "0%", "−5%"]);
  assert.deepEqual(O.overnightSeries({ main: { curve: [{ date: "2027-01-04", ret: 0 }] } }), []);
  assert.deepEqual(O.compareRows(run).map((x) => x.name), ["目前條件", "買賣滑價各多 0.1%"]);
  assert.deepEqual(O.compareRows({ main: { avg_net: null }, compare: run.compare }), []);
});

test("規則只收在一個「原版策略說明」，數字和登記的一樣", () => {
  assert.equal(detail.match(/<details class="how"/g).length, 1);
  const c = JSON.parse(readFileSync(new URL("../../config/overnight_registration.json", import.meta.url), "utf-8"));
  const has = (t) => assert.ok(detail.includes(t), t);
  has(`${c.rule.cutoff} 以前`); has(`超過 ${(c.rule.min_pred * 100).toFixed(1)}%`); has(`合計 ${((c.costs.main[0] + c.costs.main[1]) * 100).toFixed(3)}%`);
  has(`完成 ${c.judge.min_trades} 筆交易`); has(`滿 ${c.judge.months} 個月`); has(`${c.judge.max_months} 個月`);
  has(`最大跌幅到 ${-c.judge.stop_drawdown * 100}%`); has(`完成 ${c.judge.stop_t_min_trades} 筆後還是`);
  has("不會真的下單"); has("能不能賺錢還沒驗證");
});

const cfg = (f) => JSON.parse(readFileSync(new URL(`../../config/${f}`, import.meta.url), "utf-8"));
const voted = { ...run, name: "隔日沖投票版", versus: { state: "running", days: 40, both: 30, same: 22, judge_on: "2028-01-04", vote: { avg_day: 0.002, return: 0.08, max_drawdown: -0.03 }, main: { avg_day: 0.001, return: 0.04, max_drawdown: -0.05 },
  main_curve: [{ date: "2027-01-04", ret: 0 }, { date: "2027-01-05", ret: 0.04 }] } };

test("投票版的走勢多一條同一段日子的隔日沖；比較只有這兩列，有結論才寫誰好", () => {
  assert.deepEqual(O.overnightSeries(voted).map((x) => x.name), ["0050", "原版", "隔日沖投票版"]);
  assert.deepEqual(O.versusRows(voted).map((x) => [x.name, x.return]), [["投票版", 0.08], ["原版", 0.04]]);
  assert.deepEqual([O.versusRows(run), O.versusRows({ versus: null })], [[], []]);
  assert.equal(O.versusText(voted), "");
  assert.match(O.versusText({ versus: { state: "same" } }), /兩版差不多/);
});

test("投票版的規則：數字和登記的一樣，賺賠和成本跟隔日沖同一套", () => {
  const v = cfg("overnight_vote_registration.json"), m = cfg("overnight_registration.json");
  for (const k of ["rule", "costs", "judge"]) assert.deepEqual(v[k], m[k]);
  const part = detail.slice(detail.indexOf('<ul v-if="row.id === VOTE">'), detail.indexOf("<ul v-else-if"));
  for (const t of ["8 個模型", `超過 ${(v.rule.min_pred * 100).toFixed(1)}%`, `滿 ${v.compare.months} 個月`, `累積 ${v.compare.min_days} 個交易日`, `${v.compare.max_months} 個月`, "不會真的下單"]) assert.ok(part.includes(t), t);
});

const day = { saved_at: "12:55", votes: 2, asks: 3, against: "漲太多", top3: [{ stock_id: "9901", name: "假", good: "好", bad: "壞" }], news: [] };
const ai = { ...run, name: "隔日沖 AI 版", three: { state: "running", days: 40, both: 30, same: 12, judge_on: "2028-01-04", ai: { avg_day: 0.003, return: 0.1, max_drawdown: -0.02 }, vote: { avg_day: 0.002, return: 0.08, max_drawdown: -0.03 }, main: { avg_day: 0.001, return: 0.04, max_drawdown: -0.05 },
  main_curve: voted.versus.main_curve, vote_curve: [{ date: "2027-01-04", ret: 0 }, { date: "2027-01-05", ret: 0.08 }] } };

test("AI 版：三版同一段日子一起比，走勢多兩條", () => {
  assert.deepEqual(O.versusRows(ai).map((x) => [x.name, x.return]), [["AI 版", 0.1], ["投票版", 0.08], ["原版", 0.04]]);
  assert.deepEqual(O.overnightSeries(ai).map((x) => x.name), ["0050", "原版", "投票版", "隔日沖 AI 版"]);
  assert.equal(O.versusText(ai), "");
  assert.match(O.versusText({ three: { state: "ai" } }), /AI 版優於原版/);
});

test("AI 版每天寫得出理由：買哪檔、不買、今天剛決定、沒跑成都有；另外兩版不多字", () => {
  const x = O.overnightDays([{ date: "2027-01-07", status: "today", stock_id: "9901", buy: null, ai: { ...day, why: "今天的理由" } }, { date: "2027-01-06", status: "none", ai: { ...day, why: "都不好" } },
    { date: "2027-01-05", status: "missed", reason: "AI 沒有回應" }, { date: "2027-01-04", status: "bought", stock_id: "9901", buy: 10, sell: 11, sell_date: "2027-01-05", ai: { ...day, why: "量放大" } }], true);
  assert.deepEqual(x.map((r) => [r.text, r.why]), [["預計收盤買進", "今天的理由"], ["不進場", "都不好"], ["計算失敗，未買進", "AI 沒有回應"], ["", "量放大"]]);
  for (const status of ["none", "missed"]) assert.equal(O.overnightDays([{ date: "2027-01-04", status, reason: "沒有在期限前跑完" }])[0].why, "");
  assert.deepEqual([O.votesText(x[0]), O.votesText(x[1]), O.votesText({ ai: { asks: 3, votes: 0 } })], ["AI 判斷 3 次，2 次選這檔", "AI 判斷 3 次，2 次選擇不進場", "AI 判斷 3 次，結果都不同"]);
});

test("AI 版的規則：數字和登記的一樣，標題只當文字顯示", () => {
  const a = cfg("overnight_ai_registration.json"), m = cfg("overnight_registration.json");
  for (const k of ["costs", "judge"]) assert.deepEqual(a[k], m[k]);
  const part = detail.slice(detail.indexOf('<ul v-else-if="row.id === AI">'), detail.indexOf("<ul v-else>"));
  for (const t of [`選出 ${a.rule.candidates} 檔`, `判斷 ${a.ai.asks} 次`, `至少 ${a.ai.need} 次`, "13:25 前", `滿 ${a.compare.months} 個月`, `累積 ${a.compare.min_days} 個交易日`, `${a.compare.max_months} 個月`, "不會真的下單", "Yahoo 股市和中央社"]) assert.ok(part.includes(t), t);
  assert.ok(!detail.includes("v-html"));
});

test("AI 寫的理由：紀錄不改，畫面上把「賺賠」換成台灣人會講的字", () => {
  assert.equal(O.plainAi("可能一次賠 3% 以上，賺賠不划算。"), "可能一次賠 3% 以上，不划算。");
  assert.equal(O.plainAi("賺賠差不多"), "損益差不多");
  assert.equal(O.plainAi(undefined), "");
});
