// 兩邊合起來的：補記對帳之前、剛好等於現在股數的賣出；改本金的時候要說；本金一樣就不問
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { reset, srv, wrote } from "./hc-uiholdings-site.js";
import { after } from "../src/ledger.js";
import * as H from "../src/holdings.js";

const F = await import("../src/flow.js");
const { useBook } = await import("../src/book.js");
const read = (f) => readFileSync(new URL(`../src/${f}`, import.meta.url), "utf-8");

const h = { id: 1, stock_id: "9991", shares: 500, cost: 100, bought_on: "2026-01-02" };
const log = [{ id: 1, kind: "open", date: "2026-01-02", shares: 1000, price: 90 }, { id: 2, kind: "match", date: "2026-12-20", shares: 500, price: 100 }];
const sell = (date, entries = log) => after({ h, entries }, { kind: "sell", shares: 500, price: 150, date }, { today: "2026-12-25" });

test("賣的剛好等於現在的股數：照券商改之前賣的，持股留著；之後賣的才是賣光", () => {
  const r = sell("2026-12-10");
  assert.deepEqual([r.h.shares, r.h.cost], [500, 100]);
  assert.equal(Math.round(r.sale.pnl + r.sale.fees), (150 - 90) * 500); // 用那天的均價
  assert.equal(sell("2026-12-21").h, null);
  assert.equal(sell("2026-12-10", []).h, null); // 沒有明細的就是賣光
});

test("總額：均價不知道的只說賺賠沒算，不再有「舊均價估的」", () => {
  const t = H.totals([{ id: 1, stock_id: "2330", shares: 1500, cost: null, close: 120 }, { id: 2, stock_id: "0050", shares: 100, cost: 50, close: 60 }]).tw;
  assert.equal(H.gapsText(t), "（2330 未填均價，未計入損益）");
  assert.equal(t.costAmt, 5000);
});

test("賺賠不到一塊錢、本金一樣：不問；有變才問", async () => {
  reset(); srv.settings.capital = 500000; srv.settings.capital_us = 10000;
  assert.equal(await F.capitalOffer({ pnl: 0.46, market: "us" }), null);
  assert.deepEqual(await F.capitalOffer({ pnl: 1.84, market: "us" }), { from: 10000, to: 10002 });
});

test("改本金的時候先說不要關掉；還沒存到網站上的，存好了那句就不見", () => {
  assert.equal(F.TAKING, "本金更新中，請勿關閉…");
  const done = read("components/holdings/RecordDone.vue"), view = read("views/HoldingsView.vue");
  assert.ok(done.indexOf("x.note = TAKING") < done.indexOf("await changeCapital("));
  assert.match(done, /d\.late && settings\.unsaved \? LATE : ""/);
  assert.ok(view.indexOf("say(TAKING)") < view.indexOf("await changeCapital("));
  assert.match(view, /realizedTotal\(sold\.value\)/); // 只賣過美股不寫「賺 NT$0」
});

test("別台剛記過一筆一模一樣的賣出、畫面還不知道：這次真的沒存到就說沒存到，不會認錯", async () => {
  reset(); srv.trades = []; srv.entries = [];
  srv.holdings = [{ id: 1, stock_id: "0056", shares: 3000, cost: 36.5, bought_on: "2025-03-10", stop: null, note: "" }];
  const book = useBook();
  await book.load();
  srv.trades = [{ id: 70, stock_id: "0056", shares: 500, price: 40, sold_on: "2026-12-24", pnl: 1, market: "tw" }]; // 別台記的
  reset({ fail: /sell$/ });
  await assert.rejects(F.write(book, { kind: "sell", stock: h, h: book.held({ stock_id: "0056" }), v: { shares: 500, price: 40, date: "2026-12-24" } }), (e) => !e.unsure);
  assert.deepEqual(wrote(), ["POST /holdings/1/sell"]);
});

// 用真的瀏覽器看到的（12/25）：這幾條沒有瀏覽器測不到，至少釘住寫法
test("面板：明細不會被壓扁；上一件事的回報不蓋在下一個面板上；斷線時「有沒有存到」那句還在；月曆選完游標有地方回", () => {
  const css = read("components/holdings/holdings.css"), view = read("views/HoldingsView.vue");
  assert.match(css, /\.sheet \.logs \{[^}]*overflow: clip/);
  for (const f of ["function record(x)", "async function openStock(", "function openLog(x)"]) assert.match(view.slice(view.indexOf(f), view.indexOf(f) + 900), /hush\(\);/, f);
  const flow = read("components/holdings/RecordFlow.vue");
  assert.ok(flow.indexOf("{{ flow.err }}") > 0 && flow.indexOf("{{ flow.err }}") < flow.indexOf("交易紀錄載入失敗"));
  assert.match(read("components/holdings/EntryEdit.vue"), /book\.logs\[h\.id\]\?\.entries \|\| was/);
  assert.match(read("components/DateField.vue"), /if \(open\.value\) cal\.value\?\.focus\(/);
});

test("照券商改＋賣掉了：均價那格沒動時，試算用賣掉之後的均價，和存進去的一樣", async () => {
  const { readFileSync } = await import("node:fs");
  const form = readFileSync(new URL("../src/components/holdings/RecordForm.vue", import.meta.url), "utf8");
  assert.match(form, /n\.price === h\.value\.cost && sold\.h \? \{ price: sold\.h\.cost \}/);
  const card = readFileSync(new URL("../src/components/holdings/SaleCard.vue", import.meta.url), "utf8");
  assert.match(card, /await undoSale\(t\);\s+await book\.reload\(book\.held\(/);
});
