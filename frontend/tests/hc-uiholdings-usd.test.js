// 美元金額
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import * as H from "../src/holdings.js";

const read = (p) => readFileSync(new URL(`../src/${p}`, import.meta.url), "utf-8");

test("美元寫到分，配息 0.46 不會變 0；台幣照樣寫整數", () => {
  assert.equal(H.moneyIn(0.46, "US$"), "US$0.46");
  assert.equal(H.moneyIn(1234.5, "US$"), "US$1,234.50");
  assert.equal(H.moneyIn(0.1 + 0.2, "US$"), "US$0.30");
  assert.equal(H.moneyIn(2000, "US$"), "US$2,000");
  assert.equal(H.moneyIn(1234.5), "NT$1,235");
  assert.equal(H.moneyIn(null, "US$"), "—");
  const led = read("components/HoldingLedger.vue");
  assert.match(led.slice(led.indexOf("const amountText"), led.indexOf("const ready")), /cash_dividend"\) return moneyIn\(/);
});
