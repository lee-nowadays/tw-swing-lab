// 前瞻檢查還沒接上自動檢查：不寫月份、期限過了列進「要你看」；策略回測頁不列已經不是那樣的代定項目
// node --test（不用裝任何套件）
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { experimentCard, forwardPage } from "../src/forward.js";
import { todayTodo } from "../src/site.js";

const root = new URL("../../", import.meta.url);
const read = (p) => readFileSync(new URL(p, root), "utf-8");

test("前瞻檢查：後端沒給開始那句時不寫月份；期限到了還沒判定用醒目的顏色", () => {
  assert.equal(forwardPage({ experiments: [] }).startText, "自動檢查還沒接上");
  const x = experimentCard({ id: "qld_vol", state: "expired", state_text: "期限已到，還沒判定", needs_user: true });
  assert.deepEqual([x.tone, x.needsUser, x.chip], ["warn", true, "期限已到，還沒判定"]);
});

test("今天要看的事：前瞻檢查不只是碰到條件，也可能是期限到了", () => {
  const t = todayTodo({ forwardNeeds: 1 });
  assert.equal(t.items[0].text, "前瞻檢查有 1 項等你看");
});

test("模擬帳戶頁的備用句子和後端一字不差，不寫 1 月起", () => {
  const want = read("src/twswing/siteinfo.py").match(/"paper": \{"text": "([^"]+)"\}/)[1];
  assert.ok(!want.includes("1 月"));
  assert.ok(read("frontend/src/views/PaperView.vue").includes(`|| "${want}"`));
});
