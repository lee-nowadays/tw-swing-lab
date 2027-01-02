// 使用者 12/28「什麼是你要看的東西你自己分類 我只看我需要看的 一堆多餘的區塊」：分類寫在 docs/design-rules.md 第 5 節。
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { full } from "../src/full.js";
import { brokenLines } from "../src/site.js";

const read = (f) => readFileSync(new URL(`../src/${f}`, import.meta.url), "utf-8");

test("平常不顯示 Claude 看的；網址加 ?all=1 才有", () => {
  assert.equal(full.on, false);
  assert.match(read("full.js"), /\[\?&\]all=1\\b/);
});

test("會影響真錢的一定看得到，不能放進 full.on", () => {
  const t = read("views/TodayView.vue"), line = (s) => t.split("\n").find((l) => l.includes(s)) || "";
  for (const s of ["todo.headline", 'v-if="otherTodos.length"', 'v-if="usTodos"', 'v-if="banners.length"', 'v-if="broken']) { assert.ok(line(s), s); assert.ok(!line(s).includes("full.on"), s); }
  const e = read("views/ExposureView.vue");
  assert.match(e, /v-if="flags\.length \|\| \(full\.on && revWait\)"/);
  const m = read("views/MoneyView.vue");
  assert.equal((m.match(/full\.on/g) || []).length, 1); // 資產頁只收名詞解釋
});

test("今天：只有真的跌破自己那條線才出現", () => {
  const card = (lines) => ({ stock_id: "2330", lines });
  assert.deepEqual(brokenLines([card(["收盤站上 20 日線（100.00）。"])]), []);
  const r = brokenLines([card(["收盤跌破 20 日線（100.00）。", "停損價 90：未觸及（收盤價 95，高於停損價）。"]), card(["沒事。"])]);
  assert.equal(r.length, 1);
  assert.deepEqual(r[0].lines, ["收盤跌破 20 日線（100.00）。"]);
});
