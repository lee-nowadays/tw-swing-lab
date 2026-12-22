import { test } from "node:test";
import assert from "node:assert/strict";
import { parseBulk, parseShares } from "../src/bulk.js";

test("股數：數字、張、張＋零股", () => {
  assert.equal(parseShares("1350"), 1350);
  assert.equal(parseShares("1,350"), 1350);
  assert.equal(parseShares("2張"), 2000);
  assert.equal(parseShares("1張350股"), 1350);
  assert.equal(parseShares("0"), null);
  assert.equal(parseShares("abc"), null);
});

test("一次貼上：空白、Tab、逗號都可以，成本可空白，壞的行寫原因", () => {
  const r = parseBulk("0050 1350 185.2\n00631L\t2張\t150\n2330,12,1000\nqqq 3 480.5\n# 註解\n\n2454 1張 350股 1200\nxx 1 1\n2317 0 100\n0056 1000");
  assert.deepEqual(r.map((x) => [x.stock_id, x.shares, x.cost, x.error]), [
    ["0050", 1350, 185.2, ""], ["00631L", 2000, 150, ""], ["2330", 12, 1000, ""], ["QQQ", 3, 480.5, ""],
    ["2454", 1350, 1200, ""], ["XX", 1, 1, ""], ["2317", null, 100, "股數要大於 0（可寫 1350、2張 或 1張350股）"],
    ["0056", 1000, null, ""],
  ]);
});
