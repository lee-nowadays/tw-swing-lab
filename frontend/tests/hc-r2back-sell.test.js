// 記一筆日期在對帳之前的賣出：存好了但股數不會變，回應丟掉時也要認得出已經存了
import { test } from "node:test";
import assert from "node:assert/strict";

globalThis.localStorage = { getItem: () => null, setItem() {}, removeItem() {} };
globalThis.window = new EventTarget();
let shares, trades, posts, keep, lost, noTrades;
const json = (x) => new Response(JSON.stringify(x), { headers: { "content-type": "application/json" } });
globalThis.fetch = async (url, { method = "GET", body } = {}) => {
  const p = String(url).replace(/^\/api/, "").replace(/\?t=\d+$/, "");
  if (method === "POST") {
    posts += 1;
    const b = JSON.parse(body);
    if (keep) trades = [{ id: 10 + posts, stock_id: "9991", pnl: 1000, market: "tw", ...b }, ...trades];
    return lost ? new Response("", { status: 502 }) : json({ ok: true, left: shares, pnl: 1000, market: "tw" });
  }
  if (p === "/trades") { if (noTrades-- > 0) return new Response("", { status: 502 }); return json(trades); }
  return json([{ id: 1, stock_id: "9991", shares }]);
};
const { failText, recordSale: send, saleIds } = await import("../src/sell.js");
const recordSale = async (x) => send({ ...x, known: await saleIds() }); // flow.js 就是這樣呼叫
const sale = { holdingId: 1, stockId: "9991", shares: 200, price: 35, soldOn: "2026-12-10" };
const same = { id: 3, stock_id: "9991", shares: 200, price: 35, sold_on: "2026-12-10", pnl: 7, market: "tw" };
const reset = (x = {}) => { shares = 1200; trades = []; posts = 0; keep = lost = true; noTrades = 0; ({ keep = true, trades = [], noTrades = 0 } = x); };

test("對帳之前的賣出：回應丟掉、股數沒變，看到多了那筆就算記好了", async () => {
  reset();
  const r = await recordSale(sale);
  assert.deepEqual(r, { pnl: 1000, market: "tw", left: 1200 });
  assert.equal(posts, 1);
});

test("真的沒存到：照說儲存失敗；以前就有一筆一模一樣的也不會認錯", async () => {
  reset({ keep: false, trades: [same] });
  const e = await recordSale(sale).catch((x) => x);
  assert.match(failText(e), /^儲存失敗/);
});

test("送之前讀不到賣出紀錄：分不出那筆是不是剛才的，就說不確定", async () => {
  reset({ keep: false, trades: [same], noTrades: 1 });
  const e = await recordSale(sale).catch((x) => x);
  assert.match(failText(e), /無法確認有沒有儲存/);
});

test("沒有給之前有哪幾筆：只能說不確定，不會猜；送之前一定重讀，不拿畫面上那份", async () => {
  reset({ trades: [same] });
  assert.match(failText(await send(sale).catch((x) => x)), /無法確認有沒有儲存/);
  const { readFileSync } = await import("node:fs");
  const flow = readFileSync(new URL("../src/flow.js", import.meta.url), "utf8");
  assert.match(flow, /const known = x\.kind === "sell" \|\| x\.v\.sold \? await saleIds\(\) : null;/);
});
