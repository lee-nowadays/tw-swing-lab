// 策略回測頁：股息修正版（b3）早就上線、歷史價格（b4）改成每週自動下載，這兩項不再列；「研究中」目前沒有
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const v = readFileSync(new URL("../src/views/DetailsView.vue", import.meta.url), "utf-8");

test("代定設定不列 b3、b4，b1、b5 照列；標籤說明不寫研究中", () => {
  const hidden = v.match(/const HIDDEN = \[(.*)\];/)[1];
  for (const k of ["b2", "b3", "b4", "b6"]) assert.ok(hidden.includes(`"${k}"`), k);
  for (const k of ["b1", "b5"]) assert.ok(!hidden.includes(`"${k}"`), k);
  assert.ok(!v.includes("研究中＝1 月才跑"));
});
