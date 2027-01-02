// 前瞻檢查開頭那句要和規則一樣：每年平均到比較對象的一半就算過，不是要比 0050 好
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

test("前瞻檢查開頭不說要比一直抱 0050 好", () => {
  const v = readFileSync(new URL("../src/views/ForwardView.vue", import.meta.url), "utf-8");
  const head = v.slice(0, v.indexOf("<script setup>")); // 12/27：這句收進「檢查項目說明」
  for (const gone of ["比一直抱 0050 好", "優於長期持有 0050"]) assert.ok(!head.includes(gone), gone);
  assert.match(head, /比較基準的一半/);
});
