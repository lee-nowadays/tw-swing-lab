// 加入一檔時已經有這一檔：加買一定要有價、改成 N 股不蓋掉別台改的均價
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { mode, reset, srv, wrote } from "./hc-uiholdings-site.js";

const read = (p) => readFileSync(new URL(`../src/${p}`, import.meta.url), "utf-8");
const sell = await import("../src/sell.js"); // 會讀 localStorage，要等假的網站先備好

test("加買沒填價：不存；0 元和一般的價可以存", () => {
  assert.equal(sell.buyProblem({ price: null }), "請輸入成交價");
  assert.equal(sell.buyProblem({}), "請輸入成交價");
  assert.equal(sell.buyProblem({ price: 0 }), "");
  assert.equal(sell.buyProblem({ price: 110 }), "");
  // 兩個入口：改一筆買進直接用它；「買了」已經有的那檔，成交價不能空白（空白就不能存）
  assert.match(read("components/holdings/EntryEdit.vue"), /kind === "buy" && buyProblem\(/);
  const form = read("components/holdings/RecordForm.vue");
  assert.match(form, /const blankPrice = computed\(\(\) => !h\.value \|\| props\.kind === "transfer_in" \|\| \(props\.kind === "match" && !entries\.value\.length\)\)/);
  assert.match(form, /\(!k\.price \|\| okOrBlank\(x\.price, blankPrice\.value\)\)/);
});

test("照券商改：沒動的那格用網站上最新的，不是畫面上舊的；兩邊都動過股數就停下來", async () => {
  const was = { id: 1, shares: 2000, cost: 120, bought_on: null }; // 畫面上的
  const seed = (x) => { reset(x); srv.entries = []; srv.holdings = [{ id: 1, stock_id: "2317", shares: 2500, cost: 131.5, bought_on: null }]; }; // 別台剛改過
  const now = () => [srv.holdings[0].shares, srv.holdings[0].cost];
  seed(); await sell.matchTo(was, { shares: 2000, cost: 125 });
  assert.deepEqual(now(), [2500, 125]); // 只改均價：別台剛加買的股數留著
  seed(); await sell.matchTo({ ...was, shares: 2500 }, { shares: 3000, cost: 120 });
  assert.deepEqual(now(), [3000, 131.5]); // 只改股數：別台剛改的均價留著
  seed(); await assert.rejects(sell.matchTo(was, { shares: 1800, cost: 120 }), /已在其他裝置改為 2,500 股/);
  assert.deepEqual(wrote(), []);
  seed({ lost: /^PUT/ }); // 存了但回應丟掉：不說沒存到
  await sell.matchTo({ ...was, shares: 2500 }, { shares: 3500, cost: 120.25 });
  assert.deepEqual(now(), [3500, 120.25]);
  seed({ fail: /^PUT/ });
  await assert.rejects(sell.matchTo({ ...was, shares: 2500 }, { shares: 9, cost: 1 }), /網站沒有回應/);
  reset(); srv.holdings = [];
  await assert.rejects(sell.matchTo(was, { shares: 9, cost: 1 }), /已不在持股清單中/);
  assert.deepEqual(wrote(), []);
});
