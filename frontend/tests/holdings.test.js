import { test } from "node:test";
import assert from "node:assert/strict";
import { amounts, missingReason, sellCost, sharesText, signedMoney, totals } from "../src/holdings.js";

test("持倉金額：股數照寫、市值、成本、扣掉賣出費用的賺賠", () => {
  assert.equal(sharesText(17280), "17,280 股");
  const a = amounts({ stock_id: "0050", shares: 1000, cost: 100, close: 110 }, 1);
  assert.equal(a.value, 110000);
  assert.equal(a.costAmt, 100000);
  // 手續費 110000×0.1425%＝156，證交稅 ETF 0.1%＝110
  assert.equal(a.fees, 156 + 110);
  assert.equal(a.pnl, 10000 - 266);
  // 股票稅 0.3%，零股最低 1 元
  assert.equal(sellCost("2330", 10, 1000, 0.6), Math.max(1, Math.floor(10000 * 0.001425 * 0.6)) + 30);
  // 美股不扣台股費用
  assert.equal(amounts({ stock_id: "QQQ", shares: 2, cost: 400, close: 500 }).pnl, 200);
});

test("沒有收盤價的那檔不算進賺賠，說原因；美股另外加總", () => {
  const rows = [
    { stock_id: "0050", shares: 1000, cost: 100, close: 110 },
    { stock_id: "9999", shares: 1000, cost: 50, close: null },
    { stock_id: "00631L", shares: 500, cost: null, close: 200 },
    { stock_id: "QQQ", market: "us", shares: 2, cost: 400, close: null },
  ];
  const t = totals(rows, 1);
  assert.equal(t.tw.n, 3);
  assert.equal(t.tw.value, 110000 + 100000);
  assert.equal(t.tw.costAmt, 100000);
  assert.deepEqual(t.tw.missing, ["9999"]);
  assert.deepEqual(t.tw.noCost, ["00631L"]);
  assert.ok(t.tw.pnl > 0 && t.tw.pnl < 10000);
  assert.deepEqual(t.us.missing, ["QQQ"]);
  assert.match(missingReason(rows[1]), /找不到這個代號/);
  assert.match(missingReason(rows[3]), /美股更新/);
  assert.equal(missingReason(rows[0]), "");
  assert.equal(signedMoney(-1234.4), "−NT$1,234");
  assert.equal(signedMoney(5, "US$"), "+US$5");
});

test("押了多少大盤：00631L 算 2 倍，今天頁和部位分析同一個算法", async () => {
  const { leverageOf, marketExposure } = await import("../src/holdings.js");
  assert.equal(leverageOf("00631L"), 2);
  assert.equal(leverageOf("00632R"), -1);
  assert.equal(leverageOf("0050"), 1);
  const x = marketExposure([{ stock_id: "0050", shares: 100, close: 100 }, { stock_id: "00631L", shares: 100, close: 100 },
    { stock_id: "QQQ", market: "us", shares: 1, close: 500 }, { stock_id: "2330", shares: 1, close: null }]);
  assert.equal(x.value, 20000);
  assert.equal(x.exposure, 30000);
  assert.equal(x.times, 1.5);
  const fs = await import("node:fs");
  for (const f of ["TodayView", "ExposureView"]) {
    assert.match(fs.readFileSync(new URL(`../src/views/${f}.vue`, import.meta.url), "utf8"), /marketExposure\(/, f);
  }
});

test("每一頁的資料日過期都會提醒", async () => {
  const { staleLine } = await import("../src/freshness.js");
  assert.equal(staleLine("2026-12-18", "2026-12-21", "選股表"), "選股表停在 12/18，最新應該是 12/21，還沒更新到。");
  assert.equal(staleLine("2026-12-21", "2026-12-21"), "");
  assert.equal(staleLine("", "2026-12-21"), "");
});
