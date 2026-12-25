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

test("刪掉一組沒存成功：還是停在原來那一組，再按一次不會刪到別組", async () => {
  const start = () => [{ name: "甲", ids: ["2330"] }, { name: "乙", ids: ["0050"] }, { name: "丙", ids: [] }];
  let server = start(), bad = false, onPut = () => {};
  const store = {};
  globalThis.window ??= { location: {}, dispatchEvent() {} };
  globalThis.localStorage = { getItem: (k) => store[k] ?? null, setItem: (k, v) => { store[k] = v; } };
  globalThis.fetch = async (url, o = {}) => {
    if (o.method === "PUT") {
      onPut();
      if (bad) return new Response("", { status: 502 });
      server = JSON.parse(o.body).lists;
    }
    return new Response(JSON.stringify({ lists: server }), { headers: { "content-type": "application/json" } });
  };
  const { loadWatch, pickList, removeList, watch } = await import("../src/components/market/data.js");
  await loadWatch();
  bad = true;
  for (const i of [0, 1, 2]) { // 第一組、中間、最後一組
    pickList(i);
    const name = watch.name;
    await assert.rejects(removeList(i));
    assert.equal(watch.name, name);
    assert.equal(watch.lists.length, 3);
  }
  // 等的時候自己換了組：照他選的，不要拉回來
  pickList(0);
  onPut = () => pickList(watch.lists.findIndex((l) => l.name === "丙"));
  await assert.rejects(removeList(0));
  assert.equal(watch.name, "丙");
  // 就算點的剛好是畫面自己跳過去的那一組，也算他選的
  pickList(0);
  onPut = () => pickList(watch.lists.findIndex((l) => l.name === "乙"));
  await assert.rejects(removeList(0));
  assert.equal(watch.name, "乙");
  // 刪成功：和以前一樣停在接上來的那一組
  bad = false; onPut = () => {};
  pickList(0);
  await removeList(0);
  assert.deepEqual(server.map((l) => l.name), ["乙", "丙"]);
  assert.equal(watch.name, "乙");
  assert.equal(store.watch_cur, "0");
});

test("圖的刻度：寫的數字就是線的位置", async () => {
  const { axisTicks } = await import("../src/components/market/ticks.js");
  const { N } = await import("../src/components/market/fmt.js");
  const labels = (lo, hi) => { const a = axisTicks(lo, hi); return a.ticks.map((t) => N(t, a.digits)); };
  assert.deepEqual(labels(249, 258), ["250.0", "252.5", "255.0", "257.5"]);
  assert.deepEqual(labels(10, 11), ["10.00", "10.25", "10.50", "10.75", "11.00"]);
  assert.deepEqual(labels(0, 100), ["0", "25", "50", "75", "100"]);
  assert.deepEqual(labels(250, 254), ["250", "251", "252", "253", "254"]);
  for (let k = -3; k <= 6; k += 0.01) {
    for (const from of [0, -0.37, 0.61, -1]) {
      const w = 10 ** k, lo = from * w, { ticks, digits } = axisTicks(lo, lo + w);
      assert.ok(ticks.length >= 2 && ticks.length <= 6, `${lo} ${w}`);
      for (const t of ticks) {
        const text = N(t, digits);
        assert.ok(Math.abs(Number(text.replaceAll(",", "").replace("−", "-")) - t) < 1e-6, `${text} ${t}`);
        assert.doesNotMatch(text, /^−[0.]*$/);
      }
    }
  }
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

test("美股前一晚和台股隔天的散佈圖：手機點一個點就有數字，點別的地方收起來", () => {
  const dots = read("components/market/Scatter.vue");
  assert.match(dots, /@click\.stop="show\(p, i\)"/);
  assert.match(dots, /useTapAway\(box/);
});
