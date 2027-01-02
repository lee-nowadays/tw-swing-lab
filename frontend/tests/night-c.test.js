// 12/24 走查後的修正：選股、個股、市場、圖表、表格
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { streakText } from "../src/components/market/fmt.js";
import { sortRows } from "../src/components/market/sort.js";

const read = (f) => readFileSync(new URL(`../src/${f}`, import.meta.url), "utf-8");

test("表格排序：沒資料的不管升降都在最後", () => {
  const rows = [{ v: 1 }, { v: null }, { v: -5 }, { v: NaN }, { v: 3 }, { v: undefined }];
  const col = { g: (r) => r.v };
  assert.deepEqual(sortRows(rows, col, 1).slice(0, 3).map((r) => r.v), [-5, 1, 3]);
  assert.deepEqual(sortRows(rows, col, -1).slice(0, 3).map((r) => r.v), [3, 1, -5]);
  assert.deepEqual(sortRows([{ v: "b" }, { v: "" }, { v: "a" }], { ...col, s: true }, 1).map((r) => r.v), ["a", "b", ""]);
  assert.deepEqual(sortRows([{ v: false }, { v: true }], col, -1).map((r) => r.v), [true, false]);
});

test("自選股：存之前先重讀，別台裝置加的不會被蓋掉；讀不到就不送；連點幾下都存得到", async () => {
  let server = [{ name: "我的自選", ids: ["2330"] }], down = false;
  const puts = [];
  globalThis.window ??= { location: {}, dispatchEvent() {} };
  globalThis.localStorage ??= { getItem: () => null, setItem() {} };
  globalThis.fetch = async (url, o = {}) => {
    if (down) return new Response("{}", { status: 502 });
    if (o.method === "PUT") { server = JSON.parse(o.body).lists; puts.push(server); }
    return new Response(JSON.stringify({ lists: server }), { headers: { "content-type": "application/json" } });
  };
  const { loadWatch, removeList, toggleWatch, watch } = await import("../src/components/market/data.js");
  down = true;
  await assert.rejects(loadWatch());
  assert.ok(watch.failed && !watch.loaded);
  await assert.rejects(toggleWatch("0050"));
  assert.equal(puts.length, 0); // 沒載入時不會送空的
  down = false;
  await loadWatch();
  assert.ok(watch.loaded && !watch.failed);
  // 電腦在這之間加了 0050 和一組新的
  server = [{ name: "電腦新增的組", ids: ["2412"] }, { name: "我的自選", ids: ["2330", "0050"] }];
  await Promise.all([toggleWatch("2317"), toggleWatch("2454"), toggleWatch("2330")]);
  assert.deepEqual(server, [{ name: "電腦新增的組", ids: ["2412"] }, { name: "我的自選", ids: ["0050", "2317", "2454"] }]);
  assert.equal(watch.name, "我的自選");
  assert.deepEqual([...watch.ids], ["0050", "2317", "2454"]);
  // 這一組在別台裝置被刪了：說清楚，不要存回去
  server = [{ name: "電腦新增的組", ids: ["2412"] }];
  await assert.rejects(toggleWatch("1101"), /已在其他裝置修改或刪除/);
  assert.equal(server.length, 1);
  assert.equal(watch.name, "電腦新增的組");
  await assert.rejects(removeList(0), /至少要保留一個群組/);
});

test("自選股上限：一組 200 檔、20 組，前端先擋、用中文說，不送出去；移除照常", async () => {
  const ids = Array.from({ length: 200 }, (_, i) => String(1000 + i));
  let server = [{ name: "滿的", ids }], puts = 0;
  globalThis.fetch = async (url, o = {}) => {
    if (o.method === "PUT") { server = JSON.parse(o.body).lists; puts += 1; }
    return new Response(JSON.stringify({ lists: server }), { headers: { "content-type": "application/json" } });
  };
  const { addList, pickList, toggleWatch, watch } = await import("../src/components/market/data.js");
  watch.lists = server; watch.loaded = true; pickList(0);
  await assert.rejects(toggleWatch("9999"), /^Error: 每個群組最多 200 檔$/);
  assert.deepEqual([puts, watch.ids.length], [0, 200]); // 畫面上的星號也不會先亮
  await toggleWatch("1000");
  await toggleWatch("9999");
  assert.deepEqual([puts, server[0].ids.length, server[0].ids.at(-1)], [2, 200, "9999"]);
  for (let i = 2; i <= 20; i++) await addList(`第 ${i} 組`);
  assert.equal(server.length, 20);
  await assert.rejects(addList("再一組"), /^Error: 最多 20 個群組$/);
  assert.equal(server.length, 20);
  // 跟後端同一個數字
  const api = readFileSync(new URL("../../src/twswing/web/api.py", import.meta.url), "utf-8");
  assert.match(api, /class WatchGroupIn[\s\S]{0,160}max_length=200\)/);
  assert.match(api, /lists: list\[WatchGroupIn\] = Field\(min_length=1, max_length=20\)/);
});

test("法人只買賣 1 天不叫「連」", () => {
  assert.deepEqual([1, 2, -1, -5].map(streakText), ["買超 1 天", "連買 2 天", "賣超 1 天", "連賣 5 天"]);
});

test("這一批的接線和用字", () => {
  const screen = read("views/ScreenView.vue"), stock = read("views/StockView.vue"), market = read("views/MarketView.vue");
  assert.match(screen, /k: "weak".*asc: true/);
  assert.match(screen, /vwatch\(preset, \(\) => \{ picks\.value = \[\]; \}\)/);
  assert.doesNotMatch(screen, /liquidOnly\.value = false/);
  assert.doesNotMatch(screen + stock, /h: "成交金額(\\n)?（億）"/); // 這兩頁的是 20 日平均
  assert.match(stock, /if \(sid !== id\.value\) return;/);
  assert.match(stock, /・均價 \{\{/);
  assert.match(stock, /clear-after/);
  assert.doesNotMatch(market, /我的操作|燈號的四個|還沒有、之後可以加|" UTC"|max-height/);
});
