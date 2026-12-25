// 記下賣出後的那句話：美元寫到分，和下面問「要不要算進本金」的數字一樣
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { moneyIn } from "../src/holdings.js";

test("賣出訊息的賺賠和清單用同一個寫法，美元不會變成整數", () => {
  assert.equal(moneyIn(1.84, "US$"), "US$1.84");
  const sell = readFileSync(new URL("../src/sell.js", import.meta.url), "utf8");
  assert.match(sell, /moneyIn\(Math\.abs\(r\.pnl\), unit\)/);
});
