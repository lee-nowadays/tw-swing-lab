// 今天頁的台股本金欄
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import * as H from "../src/holdings.js";

const read = (p) => readFileSync(new URL(`../src/${p}`, import.meta.url), "utf-8");

test("本金欄：全形、NT$、逗號都認得；看不懂和負的是 NaN（欄位會放回原本的數字），空白才是清掉", () => {
  for (const [a, b] of [["８０００００", 800000], ["NT$900000", 900000], ["$900000", 900000], ["1,200,000", 1200000], ["1，200，000", 1200000], ["120 0000", 1200000], ["900000元", 900000], ["0", 0]]) assert.equal(H.parseMoney(a), b, a);
  for (const a of ["100萬", "abc", "1e5", "0x10", "-5"]) assert.ok(Number.isNaN(H.parseMoney(a)), a);
  for (const a of ["", "  ", null]) assert.equal(H.parseMoney(a), null);
  assert.match(read("views/TodayView.vue"), /格式不對，沒有改/);
});
