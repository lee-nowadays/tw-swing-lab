// 隔日沖放進模擬帳戶頁：跟其他策略同一種欄位，沒買、買不到、漏記都列出來，讀不到時其他帳戶照常
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import * as O from "../src/overnight.js";
import { accountRows } from "../src/paper.js";

const view = readFileSync(new URL("../src/views/PaperView.vue", import.meta.url), "utf-8");
const detail = readFileSync(new URL("../src/components/OvernightDetail.vue", import.meta.url), "utf-8");
const run = { state: "running", start_on: "2027-01-04", name: "隔日沖", main: { return: 0.05, avg_net: 0.001, curve: [{ date: "2027-01-04", ret: 0 }, { date: "2027-01-05", ret: 0.05 }] },
  hold0050: { return: 0.02, curve: [{ date: "2027-01-04", ret: 0 }, { date: "2027-01-05", ret: 0.02 }] }, compare: [{ id: "slip2", name: "每邊多差 0.1%", avg_net: -0.001, return: 0.01 }] };

test("那一列：同樣本金乘報酬，比 0050 減同一天開始的 0050，一直標著測試中", () => {
  const r = O.overnightRow(run, 1e6);
  assert.equal(Math.round(r.pnl), 50000);
  assert.ok(Math.abs(r.vs - 0.03) < 1e-12);
  assert.deepEqual([r.tag, r.started_on, r.waiting], ["測試中", "2027-01-04", false]);
  assert.equal(O.overnightRow({ ...run, state: "failed" }, 1e6).tag, "沒過");
  assert.equal(O.overnightRow({ ...run, state: "stopped" }, 1e6).tag, "已停");
  assert.equal(O.overnightRow({ ...run, state: "passed" }, 1e6).tag, "過關");
  assert.equal(O.overnightRow({ ...run, state: "unclear" }, 1e6).tag, "筆數不夠");
  const w = O.overnightRow({ ...run, state: "waiting", start_on: null }, 1e6);
  assert.deepEqual([w.waiting, w.pnl, w.return, w.vs, w.tag], [true, null, null, null, "測試中"]);
  const none = O.overnightRow({ ...run, main: { return: null }, hold0050: { return: null } }, 1e6); // 剛開始、還沒有賣完的
  assert.deepEqual([none.waiting, none.pnl, none.vs], [false, null, null]);
});

test("排在 0050 前面；讀不到時表格和原本一模一樣", () => {
  const rows = accountRows([{ id: "half", started_on: "2026-11-02", capital: 1, equity: 1.1, return: 0.1 }, { id: "0050", benchmark: true, started_on: "2026-11-02", capital: 1, equity: 1, return: 0 }]);
  assert.deepEqual(O.withOvernight(rows, O.overnightRow(run, 1)).map((a) => a.id), ["half", "overnight", "0050"]);
  assert.equal(O.withOvernight(rows, O.overnightRow(null, 1)), rows);
  assert.equal(O.overnightRow({ detail: "Not Found" }, 1), null);
  assert.match(view, /api\.get\("\/overnight"\)\.then\(.*\)\.catch\(\(\) => \{\}\)/);
});

test("選隔日沖不會存進舊模擬帳戶的設定", () => {
  const f = view.slice(view.indexOf("async function choose"), view.indexOf("const setupOpen"));
  assert.ok(f.indexOf("if (overOpen.value) return;") > 0 && f.indexOf("if (overOpen.value) return;") < f.indexOf("api.put"));
});

test("一天一列：不買、買不到、漏記、前一檔沒賣掉都說出來；晚賣的寫哪天賣", () => {
  const rows = [
    { date: "2027-01-12", status: "bought", buy: 10, sell: null, sell_date: null },
    { date: "2027-01-11", status: "missed" }, { date: "2027-01-08", status: "none" },
    { date: "2027-01-07", status: "held" }, { date: "2027-01-06", status: "bought", buy: 10, sell: 11, sell_date: "2027-01-08", net: 0.09 },
    { date: "2027-01-05", status: "bought", buy: 10, sell: 11, sell_date: "2027-01-06", net: 0.09 }, { date: "2027-01-04", status: "not_filled", stock_id: "9901" },
  ];
  const x = O.overnightDays(rows);
  assert.deepEqual(x.map((r) => r.text), ["", "那天沒跑，沒買", "沒有夠好的", "前一檔還沒賣掉，不買", "", "", "鎖漲停，沒買到"]);
  assert.deepEqual(x.map((r) => r.late), [false, false, false, false, true, false, false]);
  assert.deepEqual(O.overnightDays(null), []);
});

test("走勢線從同樣本金畫起；條件不同第一列是現在這樣，實際做不到的那種不列", () => {
  const s = O.overnightSeries(run, 1e6);
  assert.deepEqual(s.map((x) => [x.name, x.data[0].value, Math.round(x.data[1].value)]), [["0050", 1e6, 1020000], ["隔日沖", 1e6, 1050000]]);
  assert.deepEqual(O.overnightSeries({ main: { curve: [{ date: "2027-01-04", ret: 0 }] } }, 1e6), []);
  assert.deepEqual(O.compareRows(run).map((x) => x.name), ["現在這樣", "買賣價各再差 0.1%"]);
  assert.deepEqual(O.compareRows({ main: { avg_net: null }, compare: run.compare }), []);
});

test("規則只收在一個「隔日沖怎麼做」，數字和登記的一樣", () => {
  assert.equal(detail.match(/<details class="how"/g).length, 1);
  const c = JSON.parse(readFileSync(new URL("../../config/overnight_registration.json", import.meta.url), "utf-8"));
  const has = (t) => assert.ok(detail.includes(t), t);
  has(`${c.rule.cutoff} 以前`); has(`超過 ${(c.rule.min_pred * 100).toFixed(1)}%`); has(`共 ${((c.costs.main[0] + c.costs.main[1]) * 100).toFixed(3)}%`);
  has(`賣滿 ${c.judge.min_trades} 筆`); has(`滿 ${c.judge.months} 個月`); has(`${c.judge.max_months} 個月`);
  has(`跌 ${-c.judge.stop_drawdown * 100}%`); has(`賣滿 ${c.judge.stop_t_min_trades} 筆還`);
  has("不會真的下單"); has("還不知道會不會賺");
});

const cfg = (f) => JSON.parse(readFileSync(new URL(`../../config/${f}`, import.meta.url), "utf-8"));
const voted = { ...run, name: "隔日沖投票版", versus: { state: "running", days: 40, both: 30, same: 22, judge_on: "2028-01-04", vote: { avg_day: 0.002, return: 0.08, max_drawdown: -0.03 }, main: { avg_day: 0.001, return: 0.04, max_drawdown: -0.05 },
  main_curve: [{ date: "2027-01-04", ret: 0 }, { date: "2027-01-05", ret: 0.04 }] } };

test("投票版：自己一列排在隔日沖後面、0050 前面；一版讀不到，另一版照常", () => {
  const rows = accountRows([{ id: "half", started_on: "2026-11-02", capital: 1, equity: 1.1, return: 0.1 }, { id: "0050", benchmark: true, started_on: "2026-11-02", capital: 1, equity: 1, return: 0 }]);
  const put = (a, b) => [O.overnightRow(a, 1), O.overnightRow(b, 1, O.VOTE)].filter(Boolean).reduce((r, x) => O.withOvernight(r, x), rows).map((a) => a.id);
  assert.deepEqual(put(run, voted), ["half", O.ID, O.VOTE, "0050"]);
  assert.deepEqual(put(null, voted), ["half", O.VOTE, "0050"]);
  assert.deepEqual(put(run, null), ["half", O.ID, "0050"]);
  assert.match(view, /api\.get\("\/overnight-vote"\)\.then\(.*\)\.catch\(\(\) => \{\}\)/);
});

test("投票版的走勢多一條同一段日子的隔日沖；比較只有這兩列，有結論才寫誰好", () => {
  assert.deepEqual(O.overnightSeries(voted, 1e6).map((x) => x.name), ["0050", "隔日沖", "隔日沖投票版"]);
  assert.deepEqual(O.versusRows(voted).map((x) => [x.name, x.return]), [["投票版", 0.08], ["隔日沖", 0.04]]);
  assert.deepEqual([O.versusRows(run), O.versusRows({ versus: null })], [[], []]);
  assert.equal(O.versusText(voted), "");
  assert.match(O.versusText({ versus: { state: "same" } }), /分不出誰好/);
});

test("投票版的規則：數字和登記的一樣，賺賠和成本跟隔日沖同一套", () => {
  const v = cfg("overnight_vote_registration.json"), m = cfg("overnight_registration.json");
  for (const k of ["rule", "costs", "judge"]) assert.deepEqual(v[k], m[k]);
  const part = detail.slice(detail.indexOf('<ul v-if="row.id === VOTE">'), detail.indexOf("<ul v-else-if"));
  for (const t of ["8 個電腦模型", `超過 ${(v.rule.min_pred * 100).toFixed(1)}%`, `滿 ${v.compare.months} 個月`, `滿 ${v.compare.min_days} 天`, `${v.compare.max_months} 個月`, "不會真的下單"]) assert.ok(part.includes(t), t);
});

test("捲到選中那個的 watch 放在它用到的東西後面：不然一打開頁面就先出錯", () => {
  const at = view.indexOf("watch(() => pickedOver.value");
  for (const x of ["const started =", "const main =", "const statusRows =", "const pickedOver ="]) assert.ok(view.indexOf(x) > 0 && view.indexOf(x) < at, x);
});

const day = { saved_at: "12:55", votes: 2, asks: 3, against: "漲太多", top3: [{ stock_id: "9901", name: "假", good: "好", bad: "壞" }], news: [] };
const ai = { ...run, name: "隔日沖 AI 版", three: { state: "running", days: 40, both: 30, same: 12, judge_on: "2028-01-04", ai: { avg_day: 0.003, return: 0.1, max_drawdown: -0.02 }, vote: { avg_day: 0.002, return: 0.08, max_drawdown: -0.03 }, main: { avg_day: 0.001, return: 0.04, max_drawdown: -0.05 },
  main_curve: voted.versus.main_curve, vote_curve: [{ date: "2027-01-04", ret: 0 }, { date: "2027-01-05", ret: 0.08 }] } };

test("AI 版：排在投票版後面，三版同一段日子一起比，走勢多兩條", () => {
  const rows = accountRows([{ id: "0050", benchmark: true, started_on: "2026-11-02", capital: 1, equity: 1, return: 0 }]);
  const got = [[run, O.ID], [voted, O.VOTE], [ai, O.AI]].map(([o, id]) => O.overnightRow(o, 1, id)).reduce((r, x) => O.withOvernight(r, x), rows).map((a) => a.id);
  assert.deepEqual(got, [...O.IDS, "0050"]);
  assert.deepEqual(O.versusRows(ai).map((x) => [x.name, x.return]), [["AI 版", 0.1], ["投票版", 0.08], ["隔日沖", 0.04]]);
  assert.deepEqual(O.overnightSeries(ai, 1e6).map((x) => x.name), ["0050", "隔日沖", "投票版", "隔日沖 AI 版"]);
  assert.equal(O.versusText(ai), "");
  assert.match(O.versusText({ three: { state: "ai" } }), /AI 版比隔日沖好/);
  assert.match(view, /api\.get\("\/overnight-ai"\)\.then\(.*\)\.catch\(\(\) => \{\}\)/);
});

test("AI 版每天寫得出理由：買哪檔、不買、今天剛決定、沒跑成都有；另外兩版不多字", () => {
  const x = O.overnightDays([{ date: "2027-01-07", status: "today", stock_id: "9901", buy: null, ai: { ...day, why: "今天的理由" } }, { date: "2027-01-06", status: "none", ai: { ...day, why: "都不好" } },
    { date: "2027-01-05", status: "missed", reason: "AI 沒有回應" }, { date: "2027-01-04", status: "bought", stock_id: "9901", buy: 10, sell: 11, sell_date: "2027-01-05", ai: { ...day, why: "量放大" } }], true);
  assert.deepEqual(x.map((r) => [r.text, r.why]), [["今天收盤買", "今天的理由"], ["不買", "都不好"], ["那天沒跑，沒買", "AI 沒有回應"], ["", "量放大"]]);
  for (const status of ["none", "missed"]) assert.equal(O.overnightDays([{ date: "2027-01-04", status, reason: "沒有在期限前跑完" }])[0].why, "");
  assert.deepEqual([O.votesText(x[0]), O.votesText(x[1]), O.votesText({ ai: { asks: 3, votes: 0 } })], ["問 3 次，2 次選這檔", "問 3 次，2 次說不買", "問 3 次，每次都不一樣"]);
});

test("AI 版的規則：數字和登記的一樣，標題只當文字顯示", () => {
  const a = cfg("overnight_ai_registration.json"), m = cfg("overnight_registration.json");
  for (const k of ["costs", "judge"]) assert.deepEqual(a[k], m[k]);
  const part = detail.slice(detail.indexOf('<ul v-else-if="row.id === AI">'), detail.indexOf("<ul v-else>"));
  for (const t of [`選出 ${a.rule.candidates} 檔`, `問 ${a.ai.asks} 次`, `至少 ${a.ai.need} 次`, "13:25 以前", `滿 ${a.compare.months} 個月`, `滿 ${a.compare.min_days} 天`, `${a.compare.max_months} 個月`, "不會真的下單", "Yahoo 股市和中央社"]) assert.ok(part.includes(t), t);
  assert.ok(!detail.includes("v-html"));
});
