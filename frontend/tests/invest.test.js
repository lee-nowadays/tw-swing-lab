import { test } from "node:test";
import assert from "node:assert/strict";
import { buyFee, groupSame, investPlans, sharesWith } from "../src/invest.js";

test("投入試算：扣手續費後的股數、三種分法、跌幅換成金額", () => {
  assert.equal(buyFee(100, 200, 0.6), Math.max(1, Math.floor(20000 * 0.001425 * 0.6)));
  const n = sharesWith(50000, 200, 0.6);
  assert.ok(n * 200 + buyFee(n, 200, 0.6) <= 50000 && (n + 1) * 200 + buyFee(n + 1, 200, 0.6) > 50000);
  const stats = { hold0050: { all: { cagr: 0.12, max_drawdown: -0.3 } }, all: { all: { cagr: 0.2, max_drawdown: -0.5 } },
    half: { all: { cagr: 0.16, max_drawdown: -0.4 } } };
  const r = investPlans(100000, { px: { "0050": 70, "00631L": 30 }, target: "00631L", stats });
  assert.deepEqual(r.map((x) => x.key), ["hold0050", "all", "half"]);
  assert.deepEqual(r[2].lines.map((l) => l.id), ["0050", "00631L"]);
  assert.equal(r[1].ddMoney, 50000);
  for (const x of r) assert.ok(x.spent <= 100000 && x.left >= 0);
  // 規則拿 0050 時，一半一半就是全部 0050
  assert.deepEqual(investPlans(100000, { px: { "0050": 70 }, target: "0050", stats })[2].lines.map((l) => l.id), ["0050"]);
  // 讀不到規則狀態：只列一直拿 0050
  assert.deepEqual(investPlans(100000, { px: { "0050": 70 }, stats }).map((x) => x.key), ["hold0050"]);
  assert.deepEqual(investPlans(0, {}), []);
});

test("買到的東西一樣的配法併成一張（規則保守時三種都是買 0050）", () => {
  const same = groupSame(investPlans(100000, { px: { "0050": 70 }, target: "0050" }));
  assert.equal(same.length, 1);
  assert.equal(same[0].names.length, 3);
  const diff = groupSame(investPlans(100000, { px: { "0050": 70, "00631L": 30 }, target: "00631L" }));
  assert.equal(diff.length, 3);
});
