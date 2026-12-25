// 今天頁幾個小地方：手續費折扣、沒填均價、這筆錢
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const read = (p) => readFileSync(new URL(`../src/${p}`, import.meta.url), "utf-8");
globalThis.localStorage ||= { getItem: () => null, setItem() {}, removeItem() {} };

test("手續費折扣：1.68、2.85 折照原樣寫，不四捨五入成 1.7、2.8", async () => {
  const { discountZhe, normDiscount } = await import("../src/settings.js");
  for (const [typed, shown] of [[1.68, 1.68], [2.85, 2.85], [2.8, 2.8], [6, 6], [65, 6.5], [10, 10]]) assert.equal(discountZhe(normDiscount(typed)), shown, typed);
  for (const f of ["TodayView", "HoldingsView"]) assert.match(read(`views/${f}.vue`), /discountZhe\(/, f);
});

test("今天頁：全部沒填均價就不寫 +0、不寫賺 NT$0", () => {
  const v = read("views/TodayView.vue");
  assert.match(v, /v-if="holdTotal\.ret != null" class="pill"/);
  assert.match(v, /exposure\.unreal != null/);
  assert.doesNotMatch(v, /\.tw\?\.pnl \?\? 0/);
});

test("這筆錢：用看得懂全形、會說看不懂的數字欄", () => {
  const v = read("components/InvestBox.vue");
  assert.match(v, /<NumField v-model="budget"/);
  assert.doesNotMatch(v, /NInputNumber/);
});
