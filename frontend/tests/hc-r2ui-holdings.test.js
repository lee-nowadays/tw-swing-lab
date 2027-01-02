// 持倉頁：賣出紀錄的合計和美元
import { test } from "node:test";
import assert from "node:assert/strict";
import * as H from "../src/holdings.js";

test("賣出紀錄的合計：只賣過美股就寫美元，不寫「賺 NT$0」", () => {
  const us = [{ market: "us", pnl: 12.3 }, { market: "us", pnl: -2 }], tw = { market: "tw", pnl: -500 };
  assert.deepEqual(H.realizedTotal(us), { sum: us[0].pnl + us[1].pnl, text: "+US$10.30", note: "美股" });
  assert.deepEqual(H.realizedTotal([tw, ...us]), { sum: -500, text: "−NT$500", note: "台股，已扣除手續費、證交稅" });
  assert.deepEqual(H.realizedTotal([{ market: "tw", pnl: null }, us[0]]).text, "+US$12.30");
  // 都沒填均價：不知道賺賠，不是賺 0
  assert.equal(H.realizedTotal([{ market: "tw", pnl: null }]), null);
  assert.equal(H.realizedTotal([]), null);
});

test("賣出紀錄一筆的賺賠：美元寫到分，台幣寫整數", () => {
  assert.equal(H.tradePnl({ market: "us", pnl: 0.46 }), "+US$0.46");
  assert.equal(H.tradePnl({ market: "us", pnl: -1234.5 }), "−US$1,234.50");
  assert.equal(H.tradePnl({ market: "tw", pnl: 1234.4 }), "+1,234");
  assert.equal(H.tradePnl({ market: "tw", pnl: -1234.4 }), "−1,234");
  assert.equal(H.tradePnl({ market: "tw", pnl: null }), "—");
  assert.equal(H.tradePnl({ market: "tw", pnl: -0.3 }), "0"); // 寫出來是 0 就不寫正負
});
