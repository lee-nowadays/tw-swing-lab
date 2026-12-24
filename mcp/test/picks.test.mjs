import assert from "node:assert/strict";
import test from "node:test";
import { buildPicks, unavailable } from "../src/picks.js";

// 假資料，不是真的行情
const pick = (rank, id, extra = {}) => ({ stock_id: id, name: `測試${id}`, kind: "stock", pattern: "breakout", rank,
  close: 100, stop: 91.5, reason: "新高突破：創 60 日新高且帶量", date: "2026-12-24", ...extra });
const today = (extra = {}) => ({
  ready: true, date: "2026-12-24", light_text: "大盤轉弱", score: 1.8, updated_at: "2026-12-24T17:30:00+00:00",
  picks: [{ stock_id: "0050", kind: "etf", pattern: "etf", rank: 0, date: "2026-12-24" }, pick(2, "1102"), pick(1, "1101")],
  patterns: [{ key: "breakout", name: "新高突破", status: "paper", experiment: { since: "2026-12-18", until: "2027-12-17" } }],
  calendar: { tw_holidays: [] }, health: { failed_at: null, notes: [] },
  etf_rule: { line: "規則目前是保守狀態（規則的做法是拿 0050）。" },
  holding_rules: [{ stock_id: "9999" }], alerts: [], ...extra,
});
const fresh = { incomplete_days: [] };
const at = (s) => new Date(`${s}+08:00`);

test("12/28 早上：12/25 休市，用 12/24 收盤，就算網站的休市表漏了 12/25", () => {
  const r = buildPicks(today(), fresh, at("2026-12-28T07:24:00"));
  assert.equal(r.status, "ok");
  assert.equal(r.for_date, "2026-12-28");
  assert.equal(r.data_date, "2026-12-24");
  assert.deepEqual(r.picks.map((p) => p.code), ["1101", "1102"]);
  assert.deepEqual(Object.keys(r.picks[0]), ["rank", "code", "name", "reason", "close", "stop", "warning", "warning_status"]);
  assert.equal(r.rules[0].state, "模擬實驗");
  assert.ok(!JSON.stringify(r).includes("9999")); // 持股不外流
});

test("沒有警示和不知道分得開", () => {
  const picks = [
    pick(1, "1101", { attention_status: "listed", attention: "注意股：…" }),
    pick(2, "1102", { attention_status: "clear", attention: null }),
    pick(3, "1103", { attention_status: "unknown", attention: null }),
    pick(4, "1104"), // 後端還是舊版，沒有這一欄
  ];
  const r = buildPicks(today({ picks }), fresh, at("2026-12-28T07:24:00")).picks;
  assert.deepEqual(r.map((p) => p.warning_status), ["listed", "clear", "unknown", "unknown"]);
  assert.equal(r[1].warning, null);
  for (const i of [0, 2, 3]) assert.ok(r[i].warning);
});

test("12/24 的更新沒跑：12/28 不列 12/23 的舊名單", () => {
  const old = today({ date: "2026-12-23", picks: [pick(1, "1101", { date: "2026-12-23" })], health: { failed_at: "x" } });
  const r = buildPicks(old, fresh, at("2026-12-28T07:24:00"));
  assert.equal(r.status, "stale");
  assert.deepEqual(r.picks, []);
  assert.match(r.message, /12\/23.*12\/24.*失敗/);
});

test("休市、週末", () => {
  for (const t of ["2026-12-25T07:24:00", "2026-12-26T07:24:00"]) {
    const r = buildPicks(today(), fresh, at(t));
    assert.equal(r.status, "closed");
    assert.deepEqual(r.picks, []);
    assert.match(r.message, /12\/28/);
  }
});

test("更新完的當天晚上：名單是下一個交易日的", () => {
  const r = buildPicks(today(), fresh, at("2026-12-24T21:00:00"));
  assert.equal(r.status, "ok");
  assert.equal(r.for_date, "2026-12-28");
});

test("交易日晚上 8 點後還沒更新：過期", () => {
  assert.equal(buildPicks(today(), fresh, at("2026-12-28T19:59:00")).status, "ok");
  assert.equal(buildPicks(today(), fresh, at("2026-12-28T20:00:00")).status, "stale");
});

test("沒有候選、資料沒收齊、規則狀態讀不到、還沒有資料", () => {
  const now = at("2026-12-28T07:24:00");
  assert.equal(buildPicks(today({ picks: [] }), fresh, now).status, "no_picks");
  assert.equal(buildPicks(today(), { incomplete_days: ["2026-12-24"] }, now).status, "incomplete");
  assert.equal(buildPicks(today(), null, now).status, "incomplete");
  assert.equal(buildPicks(today({ patterns: [] }), fresh, now).status, "incomplete");
  assert.equal(buildPicks({ ready: false }, fresh, now).status, "stale");
  for (const r of [buildPicks(today(), null, now), unavailable("x")]) assert.deepEqual(r.picks, []);
});
