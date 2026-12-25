import { test } from "node:test";
import assert from "node:assert/strict";
import { amounts, missingReason, sellCost, sharesText, signedMoney, totals } from "../src/holdings.js";

test("持倉金額：股數照寫、市值、成本、扣掉賣出費用的賺賠", () => {
  assert.equal(sharesText(12340), "12,340 股");
  const a = amounts({ stock_id: "0050", shares: 1000, cost: 100, close: 110 }, 1);
  assert.equal(a.value, 110000);
  assert.equal(a.costAmt, 100000);
  // 手續費 110000×0.1425%＝156，證交稅 ETF 0.1%＝110
  assert.equal(a.fees, 156 + 110);
  assert.equal(a.pnl, 10000 - 266);
  // 股票稅 0.3%，零股最低 1 元
  assert.equal(sellCost("2330", 10, 1000, 0.6), Math.max(1, Math.floor(10000 * 0.001425 * 0.6)) + 30);
  // 美股不扣台股費用
  assert.equal(amounts({ stock_id: "QQQ", shares: 2, cost: 400, close: 500 }).pnl, 200);
});

test("沒有收盤價的那檔不算進賺賠，說原因；美股另外加總", () => {
  const rows = [
    { stock_id: "0050", shares: 1000, cost: 100, close: 110 },
    { stock_id: "9999", shares: 1000, cost: 50, close: null },
    { stock_id: "00631L", shares: 500, cost: null, close: 200 },
    { stock_id: "QQQ", market: "us", shares: 2, cost: 400, close: null },
  ];
  const t = totals(rows, 1);
  assert.equal(t.tw.n, 3);
  assert.equal(t.tw.value, 110000 + 100000);
  assert.equal(t.tw.costAmt, 100000);
  assert.deepEqual(t.tw.missing, ["9999"]);
  assert.deepEqual(t.tw.noCost, ["00631L"]);
  assert.ok(t.tw.pnl > 0 && t.tw.pnl < 10000);
  assert.deepEqual(t.us.missing, ["QQQ"]);
  assert.match(missingReason(rows[1]), /找不到這個代號/);
  assert.match(missingReason(rows[3]), /美股更新/);
  assert.equal(missingReason(rows[0]), "");
  assert.equal(signedMoney(-1234.4), "−NT$1,234");
  assert.equal(signedMoney(5, "US$"), "+US$5");
});

test("押了多少大盤：00631L 算 2 倍，今天頁和部位分析同一個算法", async () => {
  const { leverageOf, marketExposure } = await import("../src/holdings.js");
  assert.equal(leverageOf("00631L"), 2);
  assert.equal(leverageOf("00632R"), -1);
  assert.equal(leverageOf("0050"), 1);
  const x = marketExposure([{ stock_id: "0050", shares: 100, close: 100 }, { stock_id: "00631L", shares: 100, close: 100 },
    { stock_id: "QQQ", market: "us", shares: 1, close: 500 }, { stock_id: "2330", shares: 1, close: null }]);
  assert.equal(x.value, 20000);
  assert.equal(x.exposure, 30000);
  assert.equal(x.times, 1.5);
  const fs = await import("node:fs");
  for (const f of ["TodayView", "ExposureView"]) {
    assert.match(fs.readFileSync(new URL(`../src/views/${f}.vue`, import.meta.url), "utf8"), /marketExposure\(/, f);
  }
});

test("每一頁的資料日過期都會提醒", async () => {
  const { staleLine } = await import("../src/freshness.js");
  assert.equal(staleLine("2026-12-18", "2026-12-21", "選股表"), "選股表停在 12/18，最新應該是 12/21，還沒更新到。");
  assert.equal(staleLine("2026-12-21", "2026-12-21"), "");
  assert.equal(staleLine("", "2026-12-21"), "");
});

test("日期欄打字：各種寫法都認得，看不懂或未來的不收（12/24）", async () => {
  const { parseDay } = await import("../src/dates.js");
  const p = (s) => parseDay(s, "2026-12-24");
  for (const s of ["20251224", "2025/12/24", "2025-12-24", "2025.12.24", "2025年12月24日", "114/12/24", "1141224", "251224", "25/12/24", " 2025 12 24 "]) assert.equal(p(s), "2025-12-24", s);
  assert.equal(p("2025/3/7"), "2025-03-07");
  // 沒寫年份：最近一個過去的那天
  assert.equal(p("12/24"), "2026-12-24");
  assert.equal(p("1225"), "2025-12-25");
  assert.equal(p("3/7"), "2026-03-07");
  assert.equal(p(""), null);
  assert.equal(p(null), null);
  for (const s of ["20261225", "20250230", "2025/13/1", "abc", "12", "2025", "202512", "1/2/3/4", "00000000"]) assert.equal(p(s), "", s);
});

test("持倉頁（12/24）：改股數和均價不用選種類、日期欄都有標題能打字、沒有唯讀的日期欄", async () => {
  const { readFileSync } = await import("node:fs");
  const read = (f) => readFileSync(new URL(`../src/${f}`, import.meta.url), "utf-8");
  // 12/25 改成「記一筆」：第一步就有「和券商數字不一樣」，帶著現在的股數和均價
  const { ASK, MAIN } = await import("../src/record.js");
  assert.ok(MAIN.includes("match") && ASK.match.shares && ASK.match.price);
  assert.match(read("sell.js"), /\/match`/);
  const all = read("components/holdings/RecordForm.vue") + read("components/holdings/EntryEdit.vue");
  assert.doesNotMatch(all, /input-readonly|<NDatePicker/);
  const fields = all.match(/<DateField [^\n]*/g);
  assert.equal(fields.length, 3);
  for (const t of fields) assert.match(t, / :?label="[^"]+"/);
});

test("點進欄位就全選，已經在裡面再點一次不選（12/24）", async () => {
  const { selectOnEnter } = await import("../src/fields.js");
  let n = 0;
  const input = { tagName: "INPUT", select: () => { n += 1; } };
  const f = selectOnEnter();
  f.onFocusin(); f.onClick({ target: input });
  f.onClick({ target: input });
  assert.equal(n, 1);
  f.onFocusin(); f.onClick({ target: { tagName: "BUTTON" } });
  assert.equal(n, 1);
});
