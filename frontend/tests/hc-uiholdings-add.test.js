// 加入一檔時已經有這一檔：加買一定要有價、改成 N 股不蓋掉別台改的均價
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { mode, reset, srv, wrote } from "./hc-uiholdings-site.js";

const read = (p) => readFileSync(new URL(`../src/${p}`, import.meta.url), "utf-8");
const sell = await import("../src/sell.js"); // 會讀 localStorage，要等假的網站先備好

test("加買沒填價：不存；0 元和一般的價可以存", () => {
  assert.equal(sell.buyProblem({ price: null }), "成交價要填");
  assert.equal(sell.buyProblem({}), "成交價要填");
  assert.equal(sell.buyProblem({ price: 0 }), "");
  assert.equal(sell.buyProblem({ price: 110 }), "");
  // 三個入口都用它：加入一檔的「加買」、加買分頁、改一筆買進
  const led = read("components/HoldingLedger.vue"), view = read("views/HoldingsView.vue");
  assert.match(view.slice(view.indexOf("function saveSame")), /buyProblem\(/);
  assert.equal(led.match(/kind === "buy"[^\n]*buyProblem\(/g)?.length, 2);
});

test("改成 N 股、均價空白：留網站上最新的均價，不是畫面上舊的", async () => {
  reset();
  srv.holdings = [{ id: 1, stock_id: "2317", shares: 2500, cost: 131.5 }]; // 別台剛改過
  await sell.matchShares(1, 3000, null);
  assert.deepEqual([srv.holdings[0].shares, srv.holdings[0].cost], [3000, 131.5]);
  await sell.matchShares(1, 3000, 140);
  assert.equal(srv.holdings[0].cost, 140);
  mode.lost = /^PUT/; // 存了但回應丟掉：不說沒存到
  await sell.matchShares(1, 3500, 120.25);
  assert.equal(srv.holdings[0].shares, 3500);
  reset({ fail: /^PUT/ });
  await assert.rejects(sell.matchShares(1, 9, null), /後端沒回應/);
  reset(); srv.holdings = [];
  await assert.rejects(sell.matchShares(1, 9, null), /已經不在持倉/);
  assert.deepEqual(wrote(), []);
});
