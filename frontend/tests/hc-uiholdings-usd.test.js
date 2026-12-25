// 美元金額
import { test } from "node:test";
import assert from "node:assert/strict";
import * as H from "../src/holdings.js";
import { logLine } from "../src/record.js";

test("美元寫到分，配息 0.46 不會變 0；台幣照樣寫整數", () => {
  assert.equal(H.moneyIn(0.46, "US$"), "US$0.46");
  assert.equal(H.moneyIn(1234.5, "US$"), "US$1,234.50");
  assert.equal(H.moneyIn(0.1 + 0.2, "US$"), "US$0.30");
  assert.equal(H.moneyIn(2000, "US$"), "US$2,000");
  assert.equal(H.moneyIn(1234.5), "NT$1,235");
  assert.equal(H.moneyIn(null, "US$"), "—");
  assert.equal(logLine({ kind: "cash_dividend", amount: 0.46, date: "2026-01-05", h: { stock_id: "QQQ" } }).right, "US$0.46");
});
