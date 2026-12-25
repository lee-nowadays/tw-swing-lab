// 賣出的賺賠：存之前先看、記好了、最近記的、點開那一筆，美元都寫到分，和「要不要算進本金」的數字一樣
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { moneyIn, signedIn } from "../src/holdings.js";
import { changes, logLine } from "../src/record.js";

const at = (shares) => ({ shares, cost: 10, dividends: 0 });
test("美元的賺賠到處都寫到分，幾毛也不會變成 0", () => {
  assert.equal(moneyIn(1.84, "US$"), "US$1.84");
  assert.deepEqual([signedIn(1.84, "US$"), signedIn(-0.46, "US$"), signedIn(0.001, "US$"), signedIn(-1234.4), signedIn(null)], ["+US$1.84", "−US$0.46", "US$0", "−NT$1,234", "—"]);
  const r = changes("sell", "KO", at(8), at(6), {}, { pnl: 0.46, fees: 0 }).rows.at(-1);
  assert.deepEqual([r.to, r.cls], ["+US$0.46", "pos"]);
  const x = logLine({ kind: "sell", date: "2026-12-15", h: { stock_id: "KO" }, t: { stock_id: "KO", market: "us", pnl: -0.46, shares: 2, cost: 10, price: 9.77, fees: 0 } });
  assert.deepEqual([x.right, x.cls], ["−US$0.46", "neg"]);
  const read = (f) => readFileSync(new URL(`../src/components/holdings/${f}.vue`, import.meta.url), "utf8");
  assert.match(read("SaleCard"), /signedIn\(t\.pnl, m\)/);
  assert.match(read("RecordDone"), /moneyIn\(Math\.abs\(d\.sale\.pnl\), m\)/);
});
