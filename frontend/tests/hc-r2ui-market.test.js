// 選股表、個股頁、三大法人：數字是哪一天的要說對
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import * as F from "../src/freshness.js";
import { metricsNow } from "../src/metrics.js";

const read = (p) => readFileSync(new URL(`../src/${p}`, import.meta.url), "utf-8");

test("選股表還沒更新今天：那一欄寫是哪一天的，不寫「今天」", () => {
  const f = { expected: "2026-12-16", datasets: { prices: { date: "2026-12-16" } } };
  assert.equal(F.pctHead("2026-12-15", f), "12/15\n漲跌 %");
  assert.equal(F.pctHead("2026-12-16", f), "1 日\n漲跌 %");
  // 還沒到「應該要有」的時間，股價就先進來了：個股頁已經是新的，這裡也不能說今天
  assert.equal(F.pctHead("2026-12-15", { expected: "2026-12-15", datasets: { prices: { date: "2026-12-16" } } }), "12/15\n漲跌 %");
  assert.equal(F.pctHead("2026-12-15", null), "1 日\n漲跌 %");
  assert.match(read("views/StockView.vue"), /<StaleNote v-if="scr" :date="scr\.date"/);
});

test("個股頁：選股表是前一天的時候，量比不拿前一天的當今天", () => {
  const D = { date: "2026-12-16", screener_date: "2026-12-15", bars: [{ c: 10 }, { c: 11 }], metrics: { vr: 4.6, rs: 80 } };
  const m = metricsNow(D);
  assert.equal(m.vr, null);
  assert.equal(m.rs, 80);
  assert.equal(metricsNow({ ...D, screener_date: "2026-12-16" }).vr, 4.6);
});

test("法人最新一天還沒收到：說數字算到哪一天", () => {
  const f = (d) => ({ datasets: { institutional: d && { date: d } } });
  assert.equal(F.instLag(f("2026-12-15"), "2026-12-16"), "法人的數字算到 12/15，12/16 的還沒收到。");
  assert.equal(F.instLag(f("2026-12-16"), "2026-12-16"), "");
  assert.equal(F.instLag(f("2026-12-16"), "2026-12-15"), "");
  for (const x of [null, {}, f(null)]) assert.equal(F.instLag(x, "2026-12-16"), "");
});

test("三大法人：最新一天沒收到，不會說「全市場（0 檔）」", () => {
  assert.doesNotMatch(read("views/MarketView.vue"), /last\(F\.coverage\)/);
  assert.equal(F.fullCoverage([90, 95, 1980, 2010, 96, 0, null], 2), 2010);
});
