// 月營收公布期間：還沒公布的公司先看上個月的、旁邊寫月份；創高名單只列同一個月的，提醒的話要和數字一致
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { priorTag, revenueCaveat, revenueSettled, revenueWaiting } from "../src/freshness.js";

const read = (p) => readFileSync(new URL(`../src/views/${p}.vue`, import.meta.url), "utf-8");
const pub = { reported: 24, expected: 1900, deadline: "2027-01-10", complete: null, status: "publishing", prior_month: 202611 };

test("還沒公布的公司，數字旁邊寫是哪個月的；公布了或沒有數字就不寫", () => {
  assert.equal(priorTag({ ry: -13, rvm: 202611 }), "（11 月）");
  assert.equal(priorTag({ ry: 5, rvm: null }), "");
  assert.equal(priorTag({}), "");
  assert.equal(priorTag(undefined), "");
});

test("選股頁：公布中說還沒公布的先列上個月；創新高那張只列已經公布的", () => {
  assert.equal(revenueCaveat(pub, 202612, false),
    "12 月營收已有 24 家資料（上市櫃普通股約 1,900 家），陸續公布中（1/10 前公布）。尚未公布的公司顯示 11 月營收，並標示月份。");
  assert.match(revenueCaveat(pub, 202612, true), /。這裡只列已公布 12 月營收的公司，11 月營收創新高名單請看市場頁「月營收」。$/);
  // 過了 10 日還沒收齊：沒有上個月的可以看，照舊是空的
  const late = { ...pub, prior_month: undefined, complete: false, status: "incomplete" };
  assert.match(revenueCaveat(late, 202612, true), /資料不完整，尚未公布的公司不列出。$/);
  assert.match(revenueCaveat(late, 202612, false), /資料不完整，尚未公布的公司營收欄是空白。$/);
  assert.equal(revenueCaveat({ ...late, complete: true, status: "complete" }, 202612, false), "");
});

test("選股頁「營收創新高」不會把上個月創高的混進來", () => {
  const src = read("ScreenView");
  const body = src.slice(src.indexOf("const presets = ["), src.indexOf("\n];", src.indexOf("const presets = [")) + 3);
  const f = new Function("watch", `${body} return presets;`)({ ids: [] }).find((p) => p.k === "revhigh").f;
  assert.equal(!!f({ rh: true, ry: 20 }), true);
  assert.equal(!!f({ rh: true, ry: 20, rvm: null }), true);
  assert.equal(!!f({ rh: true, ry: 20, rvm: 202611 }), false);
});

test("持股分析：先看上個月的那幾檔也要說；年減的提醒寫是哪個月", () => {
  const rows = [{ id: "1101", n: "甲", ind: "水泥工業", rv: 3 }, { id: "1102", n: "乙", ind: "水泥工業", rv: 2, rvm: 202611 },
    { id: "1103", n: "丙", ind: "水泥工業" }];
  assert.equal(revenueWaiting(rows, 202612, pub), "1102 乙 尚無 12 月營收，先顯示 11 月。1103 丙 尚無 12 月營收，營收年減時不會提醒。");
  assert.equal(revenueWaiting(rows.slice(0, 2), 202612, pub), "1102 乙 尚無 12 月營收，先顯示 11 月。");
  assert.match(read("ExposureView"), /x\.rvm \? .*最新月/);
});

test("市場頁：說清楚下面的統計是哪個月的", () => {
  const R = { latest_month: 202611, reported_common: 1064, complete: false, pending: { latest_month: 202612 } };
  assert.equal(revenueSettled(R), "全部公布前，下面的比例、中位數和名單用 11 月營收計算（1,064 家，資料不完整）。");
  assert.match(revenueSettled({ ...R, complete: true }), /11 月營收計算（1,064 家）。/);
  assert.equal(revenueSettled({ ...R, pending: undefined }), "");
  assert.equal(revenueSettled(undefined), "");
  assert.match(read("MarketView"), /revenueSettled\(R\)/);
});

test("有單一公司營收數字的地方都有寫月份", () => {
  for (const p of ["ScreenView", "StockView", "ExposureView"]) assert.match(read(p), /priorTag\(r\)/, p);
  assert.match(read("StockView"), /m\.rvm/);
  assert.match(read("MarketView"), /tsmc_month/);
});
