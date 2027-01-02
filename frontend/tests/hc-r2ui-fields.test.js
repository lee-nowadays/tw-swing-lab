// 手續費折扣欄
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

globalThis.localStorage ??= { getItem: () => null, setItem() {}, removeItem() {} };
globalThis.window ??= new EventTarget();
const { normDiscount, parseZhe } = await import("../src/settings.js");
const read = (p) => readFileSync(new URL(`../src/${p}`, import.meta.url), "utf-8");

test("手續費折扣：2.8折、全形都認得；看不懂的是 NaN（要說一聲），空白不是", () => {
  for (const [a, b] of [["2.8折", 2.8], ["２．８", 2.8], ["6 折", 6], ["60", 60], ["0.6", 0.6]]) assert.equal(parseZhe(a), b, a);
  for (const a of ["六", "2.8.1", "-6", "0"]) assert.ok(Number.isNaN(parseZhe(a)), a);
  for (const a of ["", " ", null]) assert.equal(parseZhe(a), null);
  assert.equal(normDiscount(parseZhe("2.8折")), 0.28);
  assert.equal(read("views/TodayView.vue").match(/格式錯誤，未修改/g).length, 2);
});
