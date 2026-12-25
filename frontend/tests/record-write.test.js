// 「記一筆」真的存、復原：用假的網站走一遍
import { test } from "node:test";
import assert from "node:assert/strict";
import { reset, srv, wrote } from "./hc-uiholdings-site.js";

const { useBook } = await import("../src/book.js");
const F = await import("../src/flow.js");
const { settings } = await import("../src/settings.js");

const seed = async (h, x) => {
  reset(x); srv.trades = []; srv.entries = [];
  srv.holdings = h ? [{ id: 1, stock_id: "0056", shares: 3000, cost: 36.5, bought_on: "2025-03-10", stop: null, note: "", ...h }] : [];
  const book = useBook();
  await book.load();
  reset(x);
  return book;
};
const go = (book, kind, v) => F.write(book, { kind, stock: { stock_id: "0056" }, h: book.held({ stock_id: "0056" }), v });

test("登記新的一檔；別台剛登記過就不存，交給人選；復原就移出", async () => {
  const book = await seed(null);
  const r = await go(book, "have", { shares: 1000, price: null, date: null });
  assert.deepEqual([srv.holdings.length, srv.holdings[0].cost, srv.holdings[0].bought_on], [1, null, null]);
  const again = await F.write(book, { kind: "have", stock: { stock_id: "0056" }, h: null, v: { shares: 5, price: 1, date: null } });
  assert.equal(again.taken.shares, 1000);
  assert.equal(srv.holdings.length, 1);
  await r.undo();
  assert.equal(srv.holdings.length, 0);
});

test("記一筆明細，復原只刪剛記的那筆；分割存多出來的股數", async () => {
  const book = await seed({});
  const r = await go(book, "split", { shares: 12000, date: "2026-12-01" });
  assert.deepEqual(srv.entries.map((e) => [e.kind, e.shares]), [["open", 3000], ["split", 9000]]);
  await r.undo();
  assert.deepEqual(srv.entries.map((e) => e.kind), ["open"]);
});

test("回應丟掉但其實記好了：找得到剛記的那筆，照樣可以復原", async () => {
  const book = await seed({}, { lost: /^POST/ });
  const r = await go(book, "cash_dividend", { amount: 2700, date: "2026-12-01" });
  assert.equal(srv.entries.length, 2);
  reset();
  await r.undo();
  assert.equal(srv.entries.length, 1);
});

test("賣出：回傳賺賠和那筆紀錄；復原刪那筆紀錄", async () => {
  const book = await seed({});
  const r = await go(book, "sell", { shares: 1000, price: 40, date: "2026-12-24" });
  assert.deepEqual([r.sale.pnl, r.sale.fees, r.sale.trade.id, srv.holdings[0].shares], [3490, 10, 50, 2000]);
  await r.undo();
  assert.deepEqual(wrote(), ["POST /holdings/1/sell", "DELETE /trades/50"]);
});

test("照券商改、少的是賣掉的：先記賣出；均價一樣就不用再改；均價沒改成要說賣出記好了", async () => {
  let book = await seed({});
  await go(book, "match", { shares: 2500, price: 36.5, date: "2025-03-10", sold: { shares: 500, price: 40, date: "2026-12-24" } });
  assert.deepEqual(wrote(), ["POST /holdings/1/sell"]);
  book = await seed({});
  await go(book, "match", { shares: 2500, price: 36, date: "2025-03-10", sold: { shares: 500, price: 40, date: "2026-12-24" } });
  assert.deepEqual([srv.holdings[0].shares, srv.holdings[0].cost, srv.trades.length], [2500, 36, 1]);
  book = await seed({}, { fail: /^PUT/ });
  await assert.rejects(go(book, "match", { shares: 2500, price: 36, date: "2025-03-10", sold: { shares: 500, price: 40, date: "2026-12-24" } }), (e) => e.half && /^賣出記好了，均價還沒改/.test(e.message));
});

test("照券商改，復原就改回原本的股數、均價、日期", async () => {
  const book = await seed({});
  const r = await go(book, "match", { shares: 2800, price: 36, date: null });
  assert.deepEqual([srv.holdings[0].shares, srv.holdings[0].cost, srv.holdings[0].bought_on], [2800, 36, null]);
  await r.undo();
  assert.deepEqual([srv.holdings[0].shares, srv.holdings[0].cost, srv.holdings[0].bought_on], [3000, 36.5, "2025-03-10"]);
});

test("打到一半的字：各收各的；照券商改沒動過的欄位跟著持倉換；換一種事數字帶過去", () => {
  const h = { id: 1, stock_id: "0056", shares: 3000, cost: 36.5, bought_on: "2025-03-10" };
  const m = F.draft("match", h, h);
  assert.equal(F.filled(m), false); // 只是帶進來的不算打到一半
  m.price = 36;
  assert.equal(F.halfKind(h), "match");
  F.draft("match", h, { ...h, shares: 3500, cost: 37 });
  assert.deepEqual([m.shares, m.price], [3500, 36]);
  Object.assign(F.draft("have", { stock_id: "2317" }), { shares: 500, price: 200, date: null });
  F.carry("have", "buy", { stock_id: "2317" }, { id: 7, stock_id: "2317", shares: 1 });
  assert.deepEqual([F.drafts["7|buy"].shares, F.drafts["7|buy"].price, "2317|have" in F.drafts], [500, 200, false]);
  F.dropDrafts(h);
  assert.equal(F.halfKind(h), undefined);
  // 只打開過、沒打數字的：下次打開日期重來；打過數字的留著
  F.draft("buy", h).date = "2026-01-02";
  assert.notEqual(F.openDraft("buy", h).date, "2026-01-02");
  Object.assign(F.draft("buy", h), { shares: 5, date: "2026-01-02" });
  assert.equal(F.openDraft("buy", h).date, "2026-01-02");
});

test("賺賠和本金：沒填本金不問；算進過的才問要不要改回來，沒算過的不問", async () => {
  await seed({});
  srv.settings.capital = 500000; srv.settings.capital_us = null;
  assert.deepEqual(await F.capitalOffer({ pnl: 3490, market: "tw" }), { from: 500000, to: 503490 });
  assert.equal(await F.capitalOffer({ pnl: 10, market: "us" }), null);
  assert.equal(await F.capitalOffer({ pnl: null, market: "tw" }), null);
  const t = { id: 50, stock_id: "0056", pnl: 3490, market: "tw" };
  assert.match((await F.capitalBack(t)).text, /之前有加進本金嗎/); // 不知道有沒有算過
  F.noteCapital(t, false);
  assert.equal(await F.capitalBack(t), null);
  const r = await F.changeCapital("tw", 3490);
  F.noteCapital(t, true);
  assert.deepEqual([r.ok, r.text, settings.capital], [true, "台股本金改成 NT$503,490", 503490]);
  const q = await F.capitalBack(t);
  assert.match(q.text, /已經算進本金，要扣回來嗎？\nNT\$503,490 → NT\$500,000/);
});

test("有轉入沒填均價：清單說還沒填，不拿後端留著的舊均價算賺賠", async () => {
  const book = await seed({ cost: 22 });
  book.logs[1] = { entries: [], summary: { shares: 3000, cost_known: false } };
  assert.equal(book.rows.value[0].cost, null);
});

test("別台剛改過股數：分割、少的是賣掉的都先停下來，一筆都不存", async () => {
  const book = await seed({});
  srv.holdings[0].shares = 4000;
  await assert.rejects(go(book, "split", { shares: 8000, date: "2026-12-01" }), /剛在別的地方改成 4,000 股/);
  await assert.rejects(go(book, "match", { shares: 2500, price: 36.5, date: null, sold: { shares: 500, price: 40, date: "2026-12-24" } }), /剛在別的地方改成 4,000 股/);
  assert.deepEqual(wrote(), []);
});

test("照券商改之後別台又改過：復原不蓋掉別台的", async () => {
  const book = await seed({});
  const r = await go(book, "match", { shares: 2500, price: 36.5, date: "2025-03-10" });
  srv.holdings[0].shares = 3500;
  await assert.rejects(r.undo(), /之後又在別的地方改過/);
  assert.equal(srv.holdings[0].shares, 3500);
});

test("賣出的回應丟掉、股數又沒變（後來照券商改過）：看賣出紀錄就知道存好了，不會叫人再按一次", async () => {
  const book = await seed({}, { lost: /sell$/, still: true });
  const r = await go(book, "sell", { shares: 500, price: 40, date: "2026-12-20" });
  assert.deepEqual([r.sale.trade.shares, srv.holdings[0].shares], [500, 3000]);
});

test("兩次重讀交錯：慢回來的舊數字不蓋掉新的", async () => {
  const book = await seed({});
  const real = globalThis.fetch;
  let hold;
  globalThis.fetch = async (u, o) => { const r = await real(u, o); if (String(u) === "/api/holdings" && !hold) await new Promise((ok) => { hold = ok; }); return r; };
  const slow = book.reload();
  await new Promise((ok) => setTimeout(ok, 5));
  srv.holdings[0].shares = 3500;
  await book.reload();
  hold(); await slow;
  globalThis.fetch = real;
  assert.equal(book.rows.value[0].shares, 3500);
});
