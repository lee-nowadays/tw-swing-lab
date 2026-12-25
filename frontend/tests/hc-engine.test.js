// 模擬帳戶頁：「比 0050」要跟 0050 從同一天算起比（數字都是編的）
import { test } from "node:test";
import assert from "node:assert/strict";
import { accountRows, benchReturn } from "../src/paper.js";

const bench = { id: "hold0050", benchmark: true, started_on: "2026-10-01", capital: 1000, equity: 1080, return: 0.08,
  curve: [{ date: "2026-10-01", equity: 1000 }, { date: "2026-11-23", equity: 1200 }, { date: "2026-12-16", equity: 1080 }] };
const acc = (o) => ({ id: "early", started_on: "2026-11-23", capital: 1000, equity: 950, return: -0.05, ...o });
const near = (a, b) => assert.ok(Math.abs(a - b) < 1e-12, `${a} ≠ ${b}`);

test("晚開始的帳戶：0050 從那天起算（−10%），不是從更早的那天（+8%）", () => {
  const rows = accountRows([bench, acc()]);
  near(rows[0].vs, 0.05); // 少虧 5 個百分點；以前會寫成輸 13 個百分點
  near(benchReturn(acc(), bench), -0.1);
  assert.equal(rows[1].vs, null);
  assert.equal(rows[1].return, 0.08); // 0050 自己那一列不變
});

test("同一天開始、或沒有開始日：照舊用 0050 的報酬", () => {
  assert.equal(accountRows([bench, acc({ started_on: "2026-10-01" })])[0].vs, -0.05 - 0.08);
  assert.equal(accountRows([bench, acc({ started_on: undefined })])[0].vs, -0.05 - 0.08);
});

test("0050 沒有那天的數字：不比，不拿別天的來湊", () => {
  assert.equal(accountRows([bench, acc({ started_on: "2026-11-24" })])[0].vs, null);
  assert.equal(accountRows([{ ...bench, curve: undefined }, acc()])[0].vs, null);
  assert.equal(benchReturn(undefined, bench), null);
  assert.equal(benchReturn(acc(), undefined), null);
});
