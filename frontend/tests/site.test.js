// 第七輪網站：配法唯讀、第 1 題沒答不新買 00631L、持倉空白先登記、紅點、個股圖箭頭、重新開始確認框、暫停公告
// node --test（不用裝任何套件）
import { test } from "node:test";
import assert from "node:assert/strict";
import {
  LEGACY_SEEN, PLAN_W, badgeCount, blocksBuy, buyTarget, chartMarkers, entryHeld, needsRegister, planInfo, planKey,
  realMoneyLine, restartConfirm,
} from "../src/site.js";
import { noticeText, staleText } from "../src/freshness.js";

const names = { half: "一半照 ETF 換檔規則、一半一直拿 0050", stocks: "核心加衛星（七成 ETF 換檔規則＋三成個股）" };

test("配法：現況一半一半，唯讀，沒有「建議」，比例 1 月由你選", () => {
  const p = planInfo("half", names);
  assert.equal(p.key, "half");
  assert.equal(p.legacy, false);
  assert.equal(p.legacyNote, "");
  assert.match(p.current, /^現況：一半照 ETF 換檔規則、一半一直拿 0050/);
  assert.match(p.later, /比例 1 月由你選/);
  assert.deepEqual(p.parts.map((x) => [x.bucket, x.share]), [["長期", 0.5], ["量化", 0.5]]);
  const all = JSON.stringify(p);
  assert.doesNotMatch(all, /建議/);
  // 讀不到或亂填的配法：照現況
  assert.equal(planKey(undefined), "half");
  assert.equal(planKey("xyz"), "half");
  assert.equal(planInfo(null).key, "half");
});

test("之前選了已拿掉的配法：說明一次、不自動改，看過就不再說", () => {
  for (const k of ["seventy", "all", "stocks"]) {
    const p = planInfo(k, names);
    assert.equal(p.key, k);  // 不自動改成 half
    assert.equal(p.legacy, true);
    assert.match(p.legacyNote, /已經拿掉/);
    assert.match(p.legacyNote, /沒有自動幫你改/);
    assert.match(p.current, /你之前選的/);
    assert.equal(planInfo(k, names, LEGACY_SEEN).legacyNote, "");
  }
  // 個股那份：沒有實際下單的個股型態，先放現金
  const st = planInfo("stocks", names);
  assert.deepEqual(st.parts.map((x) => [x.bucket, Math.round(x.share * 100)]), [["量化", 70], ["量化", 30]]);
  // 全部跟規則：沒有長期那一塊
  assert.deepEqual(planInfo("all").parts.map((x) => x.bucket), ["量化"]);
  assert.equal(PLAN_W.half.rule, 0.5);
});

test("真錢那一列只寫你說的和日期", () => {
  assert.equal(realMoneyLine(), "你說過（12/19 前後）：一半 00631L、一半 0050。");
});

test("第 1 題沒答：規則轉進場，手上沒有 00631L 就新買 0050、不買 00631L", () => {
  assert.equal(buyTarget("00631L", "wait", false), "0050");
  assert.equal(buyTarget("00631L", undefined, false), "0050");  // 讀不到當成 wait
  assert.equal(buyTarget("00631L", "temporary_C", false), "00631L");
  // 手上已經有 00631L：不叫你賣（規則照舊是 00631L），但也不加買（blocksBuy）
  assert.equal(buyTarget("00631L", "wait", true), "00631L");
  assert.equal(blocksBuy("00631L", "wait"), true);
  assert.equal(blocksBuy("00631L", null), true);
  assert.equal(blocksBuy("00631L", "temporary_C"), false);
  assert.equal(blocksBuy("0050", "wait"), false);
  // 出場不受影響
  assert.equal(buyTarget("0050", "wait", true), "0050");
  assert.equal(buyTarget(null, "wait", false), null);
});

test("第 1 題沒答時才顯示「先不新買 00631L」的說明", () => {
  assert.equal(entryHeld("00631L", "wait", false), true);
  assert.equal(entryHeld("00631L", "wait", true), false);
  assert.equal(entryHeld("00631L", "temporary_C", false), false);
  assert.equal(entryHeld("0050", "wait", false), false);
});

test("持倉和賣出紀錄都是空的：先登記，不出買單", () => {
  assert.equal(needsRegister({ holdings: [], trades: [] }), true);
  assert.equal(needsRegister({ holdings: undefined, trades: undefined }), true);
  assert.equal(needsRegister({ holdings: [], trades: [], tradesFailed: true }), true);
  // 讀不到賣出紀錄：不知道有沒有，也先登記
  assert.equal(needsRegister({ holdings: [], trades: [{ id: 1 }], tradesFailed: true }), true);
  assert.equal(needsRegister({ holdings: [], trades: [{ id: 1 }] }), false);  // 賣光了：照原本的算
  assert.equal(needsRegister({ holdings: [{ id: 1, stock_id: "0050" }], trades: [] }), false);
});

test("紅點和持倉頁一樣：0050／00631L 不算", () => {
  const alerts = [{ stock_id: "0050" }, { stock_id: "00631L" }, { stock_id: "2330" }, { stock_id: "QQQ", market: "us" }];
  assert.equal(badgeCount(alerts), 2);
  assert.equal(badgeCount([]), 0);
  assert.equal(badgeCount(undefined), 0);
});

test("個股圖：實際下單畫買點、模擬實驗畫模擬，其他不畫", () => {
  const sig = [
    { date: "2026-12-05", status: "paper" },
    { date: "2026-12-01", status: "live" },
    { date: "2026-12-02", status: "removed" },
    { date: "2026-12-03" },
    { date: "2025-01-01", status: "live" },
  ];
  const dates = new Set(["2026-12-01", "2026-12-02", "2026-12-03", "2026-12-05"]);
  assert.deepEqual(chartMarkers(sig, dates), [
    { time: "2026-12-01", status: "live", text: "買點", color: "--on" },
    { time: "2026-12-05", status: "paper", text: "模擬", color: "--warn" },
  ]);
  assert.deepEqual(chartMarkers(undefined, dates), []);
  assert.equal(chartMarkers(sig).length, 3);  // 不給日期就不過濾日期
});

test("重新開始的確認框說清楚會怎樣", () => {
  const t = restartConfirm("1,000,000", "2026-12-18");
  assert.match(t, /1,000,000 元/);
  assert.match(t, /12\/18 起的紀錄/);
  assert.match(t, /起點會跟模擬實驗登記的起點對不上/);
  assert.match(t, /最好不要按/);
  assert.match(restartConfirm("5", null), /開始那天起的紀錄/);
});

test("資料暫停公告取代「晚上 8 點以後再看」", () => {
  const f = { datasets: { prices: { date: "2026-12-18" } }, expected: "2026-12-21", stale: true,
    notice: { text: "網站的每日資料更新暫停到 1 月。", data_paused: true } };
  assert.equal(noticeText(f), "網站的每日資料更新暫停到 1 月。");
  assert.equal(staleText(f), "網站的每日資料更新暫停到 1 月。");
  assert.doesNotMatch(staleText(f), /晚上 8 點/);
  // 沒有公告：照舊
  const g = { ...f, notice: null };
  assert.equal(noticeText(g), "");
  assert.match(staleText(g), /晚上 8 點/);
  assert.equal(staleText({ ...g, stale: false, expected: "2026-12-18" }), "");
});
