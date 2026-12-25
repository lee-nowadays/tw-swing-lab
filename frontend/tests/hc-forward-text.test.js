// 「回測數字」旁邊那句的備用句子和後端一字不差，不寫哪個月更新
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const read = (p) => readFileSync(new URL(`../../${p}`, import.meta.url), "utf-8");

test("今天頁、策略回測頁的備用句子和後端一樣，不寫月份", () => {
  const want = read("src/twswing/siteinfo.py").match(/"text": \("([^"]+)" if legacy/)[1];
  assert.ok(!want.includes("月"), want);
  for (const f of ["TodayView.vue", "DetailsView.vue"]) assert.ok(read(`frontend/src/views/${f}`).includes(`|| "${want}"`), f);
});
