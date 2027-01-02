// 收盤價停在比較早那天的持股
import { test } from "node:test";
import assert from "node:assert/strict";
import * as H from "../src/holdings.js";

test("收盤價停在比較早那天的，要說是哪一檔；台股和美股日期不同不算", () => {
  const y = new Date().getFullYear() === 2026 ? "" : "2026/";
  const rows = [{ id: 1, stock_id: "2999", shares: 1000, cost: 90, close: 80, close_date: "2026-10-23" }, { id: 2, stock_id: "2998", shares: 1000, cost: 40, close: 50, close_date: "2026-12-16" },
    { id: 3, stock_id: "KO", market: "us", shares: 1, cost: 60, close: 70, close_date: "2026-12-15" }];
  assert.deepEqual(H.oldCloses(rows).map((h) => h.id), [1]);
  assert.deepEqual(H.oldCloses(rows.slice(1)), []);
  const t = H.totals(rows);
  assert.equal(H.gapsText(t.tw), `（2999 只有 ${y}10/23 的收盤價）`);
  assert.equal(H.gapsText(t.us), "");
  assert.equal(t.tw.value, 130000); // 總額照舊算進去
  // 只登記那一檔時，用網站資料的日期比（今天頁）
  assert.equal(H.gapsText(H.totals(rows.slice(0, 1), 0.6, "2026-12-16").tw), `（2999 只有 ${y}10/23 的收盤價）`);
  assert.equal(H.gapsText(H.totals(rows.slice(1), 0.6, "2026-12-16").us), "");
  // 好幾檔停在同一天的寫在一起
  const more = [...rows, { ...rows[0], id: 4, stock_id: "2997" }, { ...rows[0], id: 5, stock_id: "2996", close_date: "2026-11-02" }];
  assert.equal(H.gapsText(H.totals(more).tw), `（2999、2997 只有 ${y}10/23 的收盤價；2996 只有 ${y}11/2 的收盤價）`);
  // 還沒有收盤價的只說缺價；部位分析只給 missing、noCost 也能用
  assert.deepEqual(H.oldCloses([{ stock_id: "2330", close: null }, rows[1]]), []);
  assert.equal(H.gapsText({ missing: ["2330"], noCost: [] }), "（2330 沒有股價，沒算進去）");
});
