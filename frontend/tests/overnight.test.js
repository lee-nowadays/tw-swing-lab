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

test("那一列：同樣本金乘報酬，比 0050 減同一天開始的 0050，一直標著還沒證實", () => {
  const r = O.overnightRow(run, 1e6);
  assert.equal(Math.round(r.pnl), 50000);
  assert.ok(Math.abs(r.vs - 0.03) < 1e-12);
  assert.deepEqual([r.tag, r.started_on, r.waiting], ["還沒證實", "2027-01-04", false]);
  assert.equal(O.overnightRow({ ...run, state: "failed" }, 1e6).tag, "沒過");
  assert.equal(O.overnightRow({ ...run, state: "stopped" }, 1e6).tag, "已停");
  assert.equal(O.overnightRow({ ...run, state: "passed" }, 1e6).tag, "過關");
  assert.equal(O.overnightRow({ ...run, state: "unclear" }, 1e6).tag, "筆數不夠");
  const w = O.overnightRow({ ...run, state: "waiting", start_on: null }, 1e6);
  assert.deepEqual([w.waiting, w.pnl, w.return, w.vs, w.tag], [true, null, null, null, "還沒證實"]);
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
  assert.deepEqual(x.map((r) => r.text), ["", "漏記", "不買", "前一檔還沒賣掉，不買", "", "", "鎖漲停，沒買到"]);
  assert.deepEqual(x.map((r) => r.late), [false, false, false, false, true, false, false]);
  assert.deepEqual(O.overnightDays(null), []);
});

test("走勢線從同樣本金畫起；成本比較第一列是現在的算法", () => {
  const s = O.overnightSeries(run, 1e6);
  assert.deepEqual(s.map((x) => [x.name, x.data[0].value, Math.round(x.data[1].value)]), [["0050", 1e6, 1020000], ["隔日沖", 1e6, 1050000]]);
  assert.deepEqual(O.overnightSeries({ main: { curve: [{ date: "2027-01-04", ret: 0 }] } }, 1e6), []);
  assert.deepEqual(O.compareRows(run).map((x) => x.name), ["現在的算法", "買賣價各再差 0.1%"]);
  assert.deepEqual(O.compareRows({ main: { avg_net: null }, compare: run.compare }), []);
});

test("規則只收在一個「怎麼算的」，數字和登記的一樣", () => {
  assert.equal(detail.match(/<details/g).length, 1);
  const c = JSON.parse(readFileSync(new URL("../../config/overnight_registration.json", import.meta.url), "utf-8"));
  const has = (t) => assert.ok(detail.includes(t), t);
  has(`${c.rule.cutoff} 以前`); has(`超過 ${(c.rule.min_pred * 100).toFixed(1)}%`); has(`扣 ${((c.costs.main[0] + c.costs.main[1]) * 100).toFixed(3)}%`);
  has(`不到 ${c.judge.min_trades} 筆`); has(`滿 ${c.judge.months} 個月`); has(`${c.judge.max_months} 個月`);
  has(`跌 ${-c.judge.stop_drawdown * 100}%`); has(`${c.judge.stop_t_min_trades} 筆後`); has(`不超過 ${c.judge.max_missed_share * 100}%`);
  has("不會送出任何真的單"); has("過了也只代表可以開始談");
});
