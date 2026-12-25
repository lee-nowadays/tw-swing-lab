// 找股票的清單、自選股、選股表的篩選、圖的刻度
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const read = (f) => readFileSync(new URL(`../src/${f}`, import.meta.url), "utf-8");
const ids = (a) => a.map((s) => s.stock_id);
const S = (stock_id, name) => ({ stock_id, name });

test("找股票：字改了，清單只留還符合的（打完整代號馬上按 Enter 不會選到上一批的第一檔）", async () => {
  const { keepMatching } = await import("../src/stocks.js");
  const zero = [S("0050", "元大台灣50"), S("00631L", "元大台灣50正2"), S("3008", "大立光00")];
  assert.deepEqual(ids(keepMatching(zero, "00631L")), ["00631L"]);
  assert.deepEqual(ids(keepMatching([S("2233", "甲"), S("2303", "乙")], "2317")), []);
  // 和後端同一個規則：代號開頭或名稱裡有；大小寫、全形都算
  assert.deepEqual(ids(keepMatching(zero, "００６３１l")), ["00631L"]);
  assert.deepEqual(ids(keepMatching(zero, "台灣50")), ["0050", "00631L"]);
  assert.deepEqual(ids(keepMatching(zero, "00")), ["0050", "00631L", "3008"]);
  assert.deepEqual(ids(keepMatching([S("00646", "元大S&P500")], "元大s&p")), ["00646"]);
  assert.deepEqual(ids(keepMatching([S("631", null)], "50")), []);
  assert.match(read("components/StockPicker.vue"), /items\.value = keepMatching\(items\.value, t\)/);
});

test("自選股：選股表裡沒有的那幾檔要列出來，順序照自選", async () => {
  const { missingIds } = await import("../src/components/market/missing.js");
  const byId = new Map([["2330", {}], ["0050", {}]]);
  assert.deepEqual(missingIds(["1434", "2330", "9999", "0050"], byId), ["1434", "9999"]);
  assert.deepEqual(missingIds(["2330"], byId), []);
  assert.deepEqual(missingIds(["2330"], undefined), []); // 選股表還沒載入：還不知道，不能說沒有數字
  for (const v of ["ScreenView", "StockView"]) assert.match(read(`views/${v}.vue`), /<WatchMissing /, v);
});

test("個股頁：讀不到選股表有「再試一次」，換頁回來也會再抓", () => {
  const stock = read("views/StockView.vue");
  assert.match(stock, /scrErr \}\} <NButton size="small" @click="loadSide">再試一次/);
  assert.match(stock, /vwatch\(id, loadSide\)/);
});

test("選股：篩選記在瀏覽紀錄，按返回還在；換篩選時指定的股票照舊清掉", () => {
  const screen = read("views/ScreenView.vue");
  assert.match(screen, /const kept = history\.state\?\.filters;/);
  assert.match(screen, /filters: \{ picks: \[\.\.\.picks\.value\], inds: \[\.\.\.inds\.value\]/); // 要複製一份：Vue 的陣列存不進瀏覽紀錄
  assert.match(screen, /vwatch\(preset, \(\) => \{ picks\.value = \[\]; \}\)/);
});
