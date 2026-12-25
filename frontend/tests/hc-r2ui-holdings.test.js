// 持倉頁：均價不完整要說、賣出紀錄的合計和美元
import { test } from "node:test";
import assert from "node:assert/strict";
import * as H from "../src/holdings.js";

const row = (x) => ({ id: 1, stock_id: "2330", market: "tw", shares: 1500, cost: 100, close: 120, ...x });
test("有轉入沒填均價：那一列和總額都要說賺賠是用舊均價估的", () => {
  const h = row({ cost_known: false });
  assert.equal(H.oldCostNote(h), "有轉入沒填均價，賺賠是用舊均價估的");
  assert.equal(H.gapsText(H.totals([h, row({ stock_id: "0050", cost_known: true })]).tw), "（2330 有轉入沒填均價，賺賠是用舊均價估的）");
  // 沒算賺賠的（沒均價、沒收盤價）不說；舊版網站沒有這個欄位也不說
  for (const x of [{ cost_known: false, cost: null }, { cost_known: false, close: null }, { cost_known: true }, {}]) {
    assert.equal(H.oldCostNote(row(x)), "");
    assert.doesNotMatch(H.gapsText(H.totals([row(x)]).tw), /舊均價/);
  }
  assert.equal(H.totals([h]).tw.costAmt, 150000); // 數字照舊
});

test("賣出紀錄的合計：只賣過美股就寫美元，不寫「賺 NT$0」", () => {
  const us = [{ market: "us", pnl: 12.3 }, { market: "us", pnl: -2 }], tw = { market: "tw", pnl: -500 };
  assert.deepEqual(H.realizedTotal(us), { sum: us[0].pnl + us[1].pnl, text: "賺 US$10.30", note: "美股" });
  assert.deepEqual(H.realizedTotal([tw, ...us]), { sum: -500, text: "賠 NT$500", note: "台股，已扣費用" });
  assert.deepEqual(H.realizedTotal([{ market: "tw", pnl: null }, us[0]]).text, "賺 US$12.30");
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
});
