// 今天頁個股候選分邊的單元測試：node --test（不用裝任何套件）
import { test } from "node:test";
import assert from "node:assert/strict";
import { paperPatternText, splitStockPicks, stocksPlanNote } from "../src/picks.js";

const exp = { since: "2026-12-18", until: "2027-06-18", months: 6 };
const picks = [
  { stock_id: "0050", kind: "etf", pattern: "etf", reason: "ETF" },
  { stock_id: "2330", kind: "stock", pattern: "a", reason: "突破", close: 600, stop: 550 },
  { stock_id: "2317", kind: "stock", pattern: "b", reason: "別的型態" },
  { stock_id: "1101", kind: "stock", pattern: "zzz", reason: "讀不到狀態" },
];

test("模擬實驗型態的候選不會變成買進候選（狀態照 API 給的，不看型態名稱）", () => {
  const pats = [{ key: "a", name: "型態A", status: "paper", experiment: exp }, { key: "b", name: "型態B", status: "live" }];
  const r = splitStockPicks(picks, pats);
  assert.deepEqual(r.live.map((p) => p.stock_id), ["2317"]);
  assert.deepEqual(r.paper.map((p) => p.stock_id), ["2330"]);
  assert.equal(r.paper[0].pattern_name, "型態A");
  assert.deepEqual(r.paper[0].experiment, exp);
  assert.deepEqual(r.unknown.map((p) => p.stock_id), ["1101"]);
});

test("同一個型態改成實際下單，候選就回到買進那邊", () => {
  const r = splitStockPicks(picks, [{ key: "a", name: "型態A", status: "live" }]);
  assert.deepEqual(r.live.map((p) => p.stock_id), ["2330"]);
  assert.equal(r.paper.length, 0);
});

test("沒有狀態資料時，一檔都不當成買進候選", () => {
  const r = splitStockPicks(picks, undefined);
  assert.equal(r.live.length, 0);
  assert.equal(r.paper.length, 0);
  assert.equal(r.unknown.length, 3);
  assert.deepEqual(splitStockPicks(undefined, undefined), { live: [], paper: [], unknown: [] });
});

test("模擬實驗型態的說明用 API 的名稱和期限", () => {
  const t = paperPatternText([{ key: "a", name: "型態A", status: "paper", experiment: exp }, { key: "b", name: "型態B", status: "live" }]);
  assert.equal(t, "型態A（2026-12-18 登記，2027-06-18 到期）");
  assert.equal(paperPatternText([]), "");
});

test("配法「七成跟規則＋個股」的說明：沒有實際下單的個股型態時才顯示，名稱照 API", () => {
  const note = stocksPlanNote([{ key: "a", name: "型態A", status: "paper" }, { key: "c", name: "型態C", status: "removed" }]);
  assert.match(note, /型態A現在是模擬實驗/);
  assert.match(note, /個股那份實際上先放現金/);
  assert.doesNotMatch(note, /型態C/);
  assert.match(stocksPlanNote([]), /現在沒有照規則每天算的個股型態/);
  assert.equal(stocksPlanNote([{ key: "a", name: "型態A", status: "live" }, { key: "b", name: "型態B", status: "paper" }]), "");
  assert.equal(stocksPlanNote(undefined), "");  // 還沒讀到狀態：先不顯示
});
