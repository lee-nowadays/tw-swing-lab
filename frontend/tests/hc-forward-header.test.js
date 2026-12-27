// 前瞻檢查開頭那句要和規則一樣：每年平均到比較對象的一半就算過，不是要比 0050 好
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

test("前瞻檢查開頭不說要比一直拿 0050 好", () => {
  const v = readFileSync(new URL("../src/views/ForwardView.vue", import.meta.url), "utf-8");
  const head = v.slice(0, v.indexOf("<script setup>")); // 12/27：這句收進「每條檢查在看什麼」
  assert.ok(!head.includes("比一直拿 0050 好"));
  assert.match(head, /比較對象的一半/);
});
