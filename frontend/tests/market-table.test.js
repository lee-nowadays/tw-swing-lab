// 市場、選股、個股：表格和圖在手機上要看得到、按得到、不會看錯
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { metricsNow, retText } from "../src/metrics.js";
import { bringFront } from "../src/components/market/sort.js";
import { dayTicks, tipLeft } from "../src/components/market/ticks.js";

const read = (p) => readFileSync(new URL(`../src/${p}`, import.meta.url), "utf-8");

test("手機選股：照哪一欄排，那一欄就在收盤旁邊；平常收起的也要畫", () => {
  const cols = [{ l: 1 }, { l: 1 }, { l: 1, more: true }, { k: "c" }, { k: "r1" }, { k: "r5", more: true }, { k: "rs" }, { k: "vr", more: true }];
  const ks = (x) => x.map((c) => c.k || "-").join(" ");
  assert.equal(ks(bringFront(cols, ["rs"])), "- - - c rs r1 r5 vr");
  const vr = bringFront(cols, ["vr"]);
  assert.equal(ks(vr), "- - - c vr r1 r5 rs");
  assert.equal(vr[4].more, false);
  assert.equal(bringFront(cols, ["r1"]), cols); // 本來就在收盤旁邊
  // 投信連買：沒有收盤那欄，兩欄投信排到外資前面
  const flow = [{ l: 1 }, { l: 1 }, { l: 1 }, { k: "f5" }, { k: "f20" }, {}, { k: "t5" }, { k: "t20" }, { k: "ts" }];
  assert.equal(ks(bringFront(flow, ["t5", "ts"])), "- - - t5 ts f5 f20 - t20");
  assert.match(read("views/ScreenView.vue"), /k: "trust".*sort: "t5", also: \["ts"\]/);
});

test("圖上的數字框：點哪裡都不會超出圖的左右邊", () => {
  for (const w of [254, 324]) for (const tip of [90, 220, w]) for (let at = 0; at <= w; at += 7) {
    const left = tipLeft(at, tip, w);
    assert.ok(left >= 0 && left + tip <= w, `${w} ${tip} ${at}`);
  }
  assert.equal(tipLeft(20, 90, 324), 32); // 放得下的時候在手指旁邊
  assert.equal(tipLeft(300, 90, 324), 198);
});

test("圖的日期：第一格和跨年那格寫四位數的年，放不下才縮", () => {
  const d = ["2026-01-15", "2026-05-20", "2026-09-10", "2027-01-04"];
  assert.deepEqual(dayTicks(d, [46, 136, 226, 316]), ["2026/1/15", "5/20", "9/10", "2027/1/4"]);
  assert.deepEqual(dayTicks(["2026-09-15", "2027-01-04"], [0, 200]), ["2026/9/15", "2027/1/4"]);
  assert.deepEqual(dayTicks(["2026-10-15", "2026-11-12", "2026-12-10", "2027-01-04"], [0, 40, 80, 120]), ["26/10/15", "11/12", "12/10", "27/1/4"]);
  assert.deepEqual(dayTicks(["2026-12-15"], [50]), ["12/15"]);
  assert.deepEqual(dayTicks([""], [50]), [""]);
});

test("報酬四格：100% 以上不寫小數，格子才放得下", () => {
  assert.equal(retText(null), "—");
  assert.equal(retText(-32.94), "−32.9%");
  assert.equal(retText(245.3), "+245%");
  assert.equal(retText(1245.3), "+1,245%");
});

test("停牌的股票：價格是最後成交那天的，漲跌也要是那天的，不是選股表的 0.00%", () => {
  const D = { date: "2026-12-29", screener_date: "2026-12-31", bars: [{ c: 50 }, { c: 49 }], metrics: { r1: 0, rs: 20 } };
  assert.ok(Math.abs(metricsNow(D).r1 + 2) < 1e-9);
  assert.equal(metricsNow(D).rs, 20);
});

test("台股排行、法人、類股和美股一樣點得進去", () => {
  const m = read("views/MarketView.vue");
  assert.match(m, /const nameCol = .*to: \(x\) => `\/stock\/\$\{x\.id\}`/);
  assert.match(m, /to: \(x\) => \(\{ path: "\/screen", query: \{ ind: x\.ind \} \}\)/);
  assert.doesNotMatch(m, /g: stock\b/);
});

test("寫死的「今天」改成資料那天；台股美股同一欄同一個名字", () => {
  for (const f of ["MarketView", "UsMarketView", "ScreenView", "UsScreenView", "StockView", "UsStockView"]) {
    const s = read(`views/${f}.vue`);
    assert.doesNotMatch(s, /h: "(今天|今日|當日|漲跌|漲跌幅) ?%"|(外資|投信|自營商) ?(今天|今日)/, f);
  }
});

test("處置股名單還沒收齊不寫在他的畫面，真的列入才寫；自選讀不到不畫星星；ETF 沒有 RS", () => {
  const s = read("views/StockView.vue");
  assert.match(s, /full\.on \|\| D\.attention_status === 'listed'/);
  for (const x of [s, read("views/UsStockView.vue")]) {
    assert.match(x, /off: !watch\.loaded && !watch\.failed/);
    assert.match(x, /v-if="!isEtf" class="tile"><div class="k">相對強度（RS）/);
  }
});

test("長表的欄位名稱留在上面：用 sticky 貼在開關下面，不用捲動事件推（會抖）；整列點得進去、選字時不跳頁", () => {
  const s = read("components/market/SortTable.vue");
  assert.match(s, /<div v-if="limit" class="colhead"/);
  assert.match(s, /\.colhead \{ position: sticky; top: var\(--mkt-h\);/);
  assert.doesNotMatch(s, /window\.addEventListener\("scroll"|translateY/);
  assert.match(s, /closest\("a, button"\) \|\| String\(getSelection\(\)\)\) return;/);
  assert.match(s, /calc\(100% - 12px\), transparent/); // 淡出只到格子的留白，不吃掉最後一位數字
});

test("圖的日期刻度：不到兩個月只寫月日（跨年也是），一年的圖才寫年份", () => {
  assert.deepEqual(dayTicks(["2026-12-28", "2026-12-30", "2027-01-05"], [0, 150, 300]), ["12/28", "12/30", "1/5"]);
  assert.deepEqual(dayTicks(["2026-01-15", "2026-12-31"], [0, 300]), ["2026/1/15", "12/31"]);
});
