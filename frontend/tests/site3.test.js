// 第七輪第三批（審查 r7/A-site2 嚴重-1、中-1～中-3、輕-6）：用原始碼核對把接線釘住
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";
import { LATER_KEYS, LATER_TEXT, laterNote, registerState } from "../src/site.js";

const SRC = new URL("../src/", import.meta.url).pathname;
const read = (p) => readFileSync(join(SRC, p), "utf-8");
const code = (s) => s.split("\n").filter((l) => !/^\s*(\/\/|\/\*|\*|<!--)/.test(l)).join("\n");
const files = () => {
  const out = [];
  for (const d of ["", "views/", "components/"]) {
    for (const f of readdirSync(join(SRC, d))) if (/\.(js|vue)$/.test(f)) out.push(d + f);
  }
  return out;
};

test("除了 settings.js 留欄位，前端沒有地方讀 core_swap、rebal、sleeve（持倉頁、我賣了不會再說換檔）", () => {
  for (const f of files()) {
    if (f === "settings.js") continue;
    assert.doesNotMatch(code(read(f)), /core_swap|settings\.rebal\b|settings\.sleeve\b/, f);
  }
});

test("會碰到真錢持股的畫面沒有買賣字眼", () => {
  const bad = /換成|可以買|加碼|叫你拿去買|換檔中|該賣|補回去買|不用再買/;
  for (const f of ["views/TodayView.vue", "views/HoldingsView.vue", "sell.js", "components/MeTabs.vue", "todo.js"]) {
    assert.doesNotMatch(code(read(f)), bad, f);
  }
});

test("「我的」每一頁都有 MeTabs（頁首短句）", () => {
  for (const v of ["TodayView", "HoldingsView", "ExposureView", "DetailsView", "PaperView", "ForwardView"]) {
    assert.match(read(`views/${v}.vue`), /<MeTabs\s*\/>/, v);
  }
});

test("settings 預設 holdings_done 是 false（沒按過就一直提醒登記）", () => {
  assert.match(read("settings.js"), /holdings_done:\s*false/);
});

test("登記了 0050、00631L 兩筆不會自動算登記完", () => {
  const h = [{ stock_id: "0050", market: "tw" }, { stock_id: "00631L", market: "tw" }];
  assert.equal(registerState({ holdings: h }), "partial");
});

test("代定清單裡 1 月才上線的項目有標明，其他沒有", () => {
  assert.deepEqual(LATER_KEYS, ["a1", "a2", "c", "alert"]);
  for (const k of LATER_KEYS) assert.equal(laterNote(k), LATER_TEXT);
  for (const k of ["a3", "b1", "b6", "money", "header"]) assert.equal(laterNote(k), "");
  assert.match(read("views/TodayView.vue"), /laterNote\(x\.key\)/);
});
