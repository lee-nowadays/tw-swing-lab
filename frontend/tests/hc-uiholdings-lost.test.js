// 刪、改的回應丟掉時：先重讀再說話
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { reset, srv } from "./hc-uiholdings-site.js";

const read = (p) => readFileSync(new URL(`../src/${p}`, import.meta.url), "utf-8");
const sell = await import("../src/sell.js"); // 會讀 localStorage，要等假的網站先備好

test("刪賣出紀錄：刪了但回應丟掉，重讀看得出來就算刪好；真的沒刪到照說刪除失敗", async () => {
  const t = { id: 7, stock_id: "2317", shares: 1000, pnl: 1234, market: "tw" };
  reset({ lost: /^DELETE/ }); srv.trades = [t];
  const r = await sell.undoSale(t);
  assert.deepEqual([r.pnl, r.market, srv.trades.length], [1234, "tw", 0]);
  assert.match(r.text, /^已刪除/);
  assert.doesNotMatch(r.text, /1,000/); // 沒收到回應，不知道放回幾股
  reset({ fail: /^DELETE/ }); srv.trades = [t];
  const e = await sell.undoSale(t).catch((x) => x);
  assert.equal(sell.failText(e, "刪除失敗"), "刪除失敗：網站沒有回應，請稍後再試");
  reset({ fail: /./ });
  const e2 = await sell.undoSale(t).catch((x) => x);
  assert.match(sell.failText(e2, "刪除失敗"), /無法確認/);
  reset();
  assert.match((await sell.undoSale(t)).text, /1,000 股已加回持股/);
});

test("改、刪一筆明細，存停損價，移出：回應丟掉時一樣先重讀", async () => {
  const seed = (x) => { reset(x); srv.holdings = [{ id: 1, stock_id: "2317", shares: 2000, cost: 110, bought_on: null, stop: null, note: "" }];
    srv.entries = [{ id: 1, kind: "open", date: "2026-10-01", shares: 2000, price: 110, fee: null, amount: null, note: null }, { id: 2, kind: "buy", date: "2026-12-01", shares: 1000, price: 200, fee: null, amount: null, note: null }]; };
  const body = { date: "2026-12-01", shares: 1500, price: 200, amount: null, fee: null, note: null };
  seed({ lost: /^PUT/ });
  const put = (await sell.putEntry(1, 2, body)).entries[1];
  assert.deepEqual([put.shares, put.fee], [1500, 99]); // 網站自己補了手續費，還是認得出存好了
  seed({ fail: /^PUT/ });
  await assert.rejects(sell.putEntry(1, 2, body), /網站沒有回應/);
  seed({ lost: /^DELETE/ });
  assert.equal((await sell.delEntry(1, 2)).entries.length, 1);
  seed({ fail: /^DELETE/ });
  await assert.rejects(sell.delEntry(1, 2), /網站沒有回應/);
  seed({ lost: /^PUT/ });
  await sell.putStop(1, 95.5);
  assert.equal(srv.holdings[0].stop, 95.5);
  seed({ fail: /^PUT/ });
  await assert.rejects(sell.putStop(1, 95.5), /網站沒有回應/);
  seed({ lost: /^DELETE/ });
  await sell.delHolding(1);
  assert.deepEqual(srv.holdings, []);
  seed({ fail: /^DELETE/ });
  await assert.rejects(sell.delHolding(1), /網站沒有回應/);
  // 頁面不直接送寫入
  for (const f of ["views/HoldingsView.vue", "book.js", "flow.js", ...["EntryEdit", "RecordDone", "RecordFlow", "RecordForm", "SaleCard", "StockPanel", "StockSearch"].map((x) => `components/holdings/${x}.vue`)]) {
    assert.doesNotMatch(read(f), /api\.(post|put|del)\(/, f);
  }
});
