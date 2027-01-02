// 第七輪網站：代定文字、真錢那句、ETF 換檔規則只顯示狀態（0050／00631L 不出任何買賣卡）、台股持倉登記完才算買單、
// 配法唯讀（網站算數字用的）、舊使用者遷移、紅點、個股圖標記、重新開始確認框、暫停公告
// node --test（不用裝任何套件）
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import {
  FALLBACK_A3, FALLBACK_HEADER, FALLBACK_MONEY, HEADER_SHORT, LEGACY_SEEN, PLAN_NAMES, PLAN_W, RULE_NOT_ADVICE,
  backtestTag, badgeCount, chartMarkers, decisionItem, decisionsView, dropRealMoneyEtf, etfRuleCard, migratedPlan,
  needsRegister, planInfo, planKey, realMoneyLine, registerDoneConfirm, registerState, registerText, restartConfirm,
  twRuleWord,
} from "../src/site.js";
import { noticeText, staleText } from "../src/freshness.js";

const root = new URL("../../", import.meta.url);
const read = (p) => readFileSync(new URL(p, root), "utf-8");
const NOTICE = JSON.parse(read("config/site_notice.json"));

// ---------- 代定文字、頁首、真錢 ----------

test("內建的頁首、第 1 題、真錢三句和 config/site_notice.json 一字不差", () => {
  assert.equal(FALLBACK_HEADER, NOTICE.decisions.header);
  assert.equal(FALLBACK_MONEY, NOTICE.decisions.money);
  assert.equal(FALLBACK_A3, NOTICE.decisions.a3);
  // 頁首短句和後端（siteinfo.HEADER_SHORT）一樣
  assert.match(read("src/twswing/siteinfo.py"), new RegExp(`HEADER_SHORT = "${HEADER_SHORT}"`));
  assert.equal(HEADER_SHORT, "兩個 AI 審查角色代定，你回來可以改；這些都不是買賣建議。");
});

test("你的真錢：money 句不寫你的配置（12/23 移出公開 repo），只寫「不做任何買賣建議」；12/26 起風險檢查照規則訂", () => {
  for (const line of [realMoneyLine(undefined), realMoneyLine(null), realMoneyLine({ items: [] })]) {
    assert.equal(line, FALLBACK_MONEY);
    assert.doesNotMatch(line, /00631L|你說過/);
    assert.match(line, /不對你的真錢做任何買賣建議；資產頁的風險檢查是照你的現況幫你訂的，只拿來對照，不保證/);
    assert.doesNotMatch(line, /建議維持|建議改/);
  }
  const api = { short: "s", header: "h", money: "m", items: [{ key: "a1", title: "t", text: "x", label: "l" }] };
  assert.equal(realMoneyLine(api), "m");
});

test("代定清單：API 有就照 API；讀不到就用內建三句，不會空白", () => {
  const fb = decisionsView(undefined);
  assert.equal(fb.complete, false);
  assert.equal(fb.short, HEADER_SHORT);
  assert.deepEqual(fb.items.map((x) => x.key), ["a3", "money"]);
  assert.equal(decisionItem(undefined, "a3").label, "沒有代定");
  assert.equal(decisionItem(undefined, "b1"), null);
  const api = { short: "s", header: "h", money: "m", items: [{ key: "b1", title: "t", text: "延長", label: "兩位代定" }, { key: "x" }] };
  const v = decisionsView(api);
  assert.equal(v.complete, true);
  assert.deepEqual(v.items.map((x) => x.key), ["b1"]);  // 沒有文字的不列
  assert.equal(decisionItem(api, "b1").text, "延長");
});

// ---------- 嚴重-1、嚴重-2：0050／00631L 不出任何買賣卡，只有規則狀態 ----------

test("ETF 切換規則卡：只寫狀態、規則的做法拿哪一檔、日期和「不是建議」", () => {
  const on = etfRuleCard(null, "00631L", "2026-12-18");
  assert.equal(on.title, "ETF 切換規則現在的狀態");
  assert.equal(on.line, "規則目前是積極狀態（規則的做法是抱 00631L）。");
  assert.equal(on.dateText, "資料日期 12/18（收盤）");
  assert.equal(on.note, "這是規則的狀態，不是對你真錢的建議。");
  assert.equal(RULE_NOT_ADVICE, on.note);
  const off = etfRuleCard(undefined, "0050", "2026-12-18");
  assert.equal(off.line, "規則目前是保守狀態（規則的做法是抱 0050）。");
  assert.equal(etfRuleCard(null, null, null).line, "規則目前的狀態讀不到。");
  assert.equal(etfRuleCard(null, null, null).dateText, "還沒有資料");
  // 後端有帶就照後端
  const api = { title: "ETF 切換規則現在的狀態", state: "保守", line: "規則目前是保守狀態（規則的做法是抱 0050）。", date: "2026-12-17" };
  assert.equal(etfRuleCard(api, "00631L", "2026-12-18").line, api.line);
  assert.equal(etfRuleCard(api, "00631L", "2026-12-18").date, "2026-12-17");
  for (const c of [on, off]) {
    const text = `${c.line}${c.dateText}`;
    for (const bad of ["買", "賣", "換成", "股", "比例", "%"]) assert.ok(!text.includes(bad), bad);
  }
  assert.equal(twRuleWord("00631L"), "積極（規則抱 00631L）");
  assert.equal(twRuleWord("0050"), "保守（規則抱 0050）");
});

test("買賣卡的最後一關（第二批擴大）：0050／00631L、QQQ 家族、台股和美股個股的買賣卡一律拿掉，資訊卡留著", () => {
  // 分析師嚴重-1、嚴重-2 的情境（調回、換檔、缺口），加上協調者第二批：要買 QQQ（選做）、QQQ 跌破 200 日線賣出、個股停損賣出
  const cards = [
    { key: "rebal", kind: "rebal", stock_id: "00631L", market: "tw" },
    { key: "swap", kind: "swap", stock_id: "00631L", market: "tw" },
    { key: "core-0050", kind: "etf", stock_id: "0050", market: "tw" },
    { key: "alert-0050", kind: "alert", stock_id: "0050" },
    { key: "s1", kind: "alert", stock_id: "2330", market: "tw" },
    { key: "us-qqq", kind: "etf", stock_id: "QQQ", market: "us", optional: true },
    { key: "us-qld", action: "賣出", stock_id: "QLD", market: "us" },
    { key: "aapl", kind: "alert", stock_id: "AAPL", market: "us" },
    { key: "p2330", kind: "stock", stock_id: "2330", market: "tw" },
    { key: "x", stock_id: "2317", shares: 1000 },
    { key: "y", stock_id: "2317", steps: ["…"] },
    { key: "info", kind: "rule_state", stock_id: "2330", market: "tw" },
  ];
  assert.deepEqual(dropRealMoneyEtf(cards).map((c) => c.key), ["info"]);
  assert.deepEqual(dropRealMoneyEtf(undefined), []);
});

test("今天頁（.vue）沒有任何買賣卡的程式：沒有要買、要賣、我買了、我賣了、股數、下單步驟", () => {
  const v = read("frontend/src/views/TodayView.vue");
  const script = v.slice(v.indexOf("<script setup>"));
  for (const gone of ["core_swap:", "rebalUpdate", "etfPlan", "coreUpdate", 'kind: "swap"', 'kind: "rebal"', "swapPending",
    "blocksBuy", "buyTarget", "settings.rebal", "settings.sleeve", "分 4 週", "sellCards", "const buys", "我買了", "我賣了",
    "buySteps", "sellSteps", "sharesFor", "markSold", "markBought", "chip sell", "chip buy", "要買 QQQ", "us-qqq", "mustBuys",
    "已經該賣的照樣"]) {
    assert.ok(!v.includes(gone), `TodayView 還有 ${gone}`);
  }
  // 持股只顯示規則的狀態（後端 holding_rules；舊後端的 alerts 也轉成狀態）
  assert.match(script, /holdingRuleCards\(data\.value\?\.holding_rules, data\.value\?\.alerts\)/);
  // QQQ 規則和美股持股在美股那一邊（UsToday），一樣只寫狀態
  const u = read("frontend/src/components/UsToday.vue");
  assert.match(v, /<UsToday v-if="market\.us" \/>/);
  assert.match(u, /usRuleCard\(/);
  assert.match(u, /holdingRuleCards\(T\.value\.holding_rules, T\.value\.alerts\)/);
  assert.doesNotMatch(u, /我買了|我賣了|要買|要賣|該賣|chip sell|chip buy/);
  // 規則狀態卡和代定清單有接上
  assert.match(script, /etfRuleCard\(data\.value\?\.etf_rule/);
  assert.doesNotMatch(v, /\{\{ rule\.note \}\}/);
  assert.match(v, /realMoneyLine\(data\.decisions\)/);
  // 試用回報（12/22）：每頁那句短句拿掉；12/24 起今天頁也不放代定清單（問了沒地方回答，內容在 config/site_notice.json）
  assert.doesNotMatch(read("frontend/src/components/MeTabs.vue"), /HEADER_SHORT/);
  assert.doesNotMatch(v, /decisionsView|TODAY_KEYS/);
});

test("紅點＝今天要你看的事有幾件（todayTodo），不再算「幾檔該賣」", () => {
  assert.equal(badgeCount({ count: 2 }), 2);
  assert.equal(badgeCount({ count: 0 }), 0);
  assert.equal(badgeCount(undefined), 0);
  assert.equal(badgeCount([{ stock_id: "2330" }]), 0);  // 舊的 alerts 陣列不算
});

// ---------- 嚴重-3：只看台股（ETF＋個股），登記完才算買單 ----------

test("持股登記：只登記了美股＝台股還是空的，要先登記（分析師情境 a）", () => {
  assert.equal(registerState({ holdings: [{ stock_id: "QQQ", market: "us" }] }), "empty");
  assert.equal(needsRegister({ holdings: [{ stock_id: "QQQ", market: "us" }] }), true);
});

test("持股登記：賣出紀錄不算數（分析師情境 b）", () => {
  // 舊版只要有任何一筆賣出紀錄就當成登記過；現在根本不看賣出紀錄
  assert.equal(registerState({ holdings: [], trades: [{ id: 1, stock_id: "2330" }] }), "empty");
  assert.equal(registerState({ holdings: undefined }), "empty");
});

test("持股登記：登記到一半（只登了 0050）不算登記完，不出買單（分析師情境 c）", () => {
  const half = [{ stock_id: "0050", market: "tw" }];
  assert.equal(registerState({ holdings: half }), "partial");
  assert.equal(needsRegister({ holdings: half, done: false }), true);
  assert.equal(needsRegister({ holdings: half, done: "true" }), true);  // 只認 true
  assert.equal(registerState({ holdings: half, done: true }), null);
  // 按了登記完、台股真的一檔都沒有：也算登記完
  assert.equal(registerState({ holdings: [{ stock_id: "QQQ", market: "us" }], done: true }), null);
  assert.match(registerText("empty"), /台股都登記完了/);
  assert.match(registerText("partial"), /一部分/);
  assert.equal(registerText(null), "");
  assert.match(registerDoneConfirm(0), /0 筆/);
  assert.match(registerDoneConfirm(2), /2 筆/);
});

// ---------- 配法（網站算數字用的） ----------

test("配法：唯讀，寫明只是網站算數字的假設、不是叫你照著買", () => {
  const p = planInfo("half", {});
  assert.equal(p.key, "half");
  assert.equal(p.legacy, false);
  assert.equal(p.legacyNote, "");
  assert.equal(p.current, "網站算數字用的配法：一半照 ETF 切換規則、一半一直抱 0050。");  // 舊後端沒帶名字也不會顯示 half
  assert.match(p.later, /不是叫你照這個比例買/);
  assert.match(p.later, /比例 1 月由你選/);
  assert.deepEqual(p.parts.map((x) => [x.bucket, x.share]), [["長期", 0.5], ["量化", 0.5]]);
  assert.doesNotMatch(JSON.stringify(p), /建議維持|建議改|（建議）/);
  assert.equal(planKey(undefined), "half");
  assert.equal(planKey("xyz"), "half");
  assert.equal(planInfo(null).key, "half");
  assert.equal(PLAN_W.half.rule, 0.5);
});

test("配法的內建名字和後端 sitenames.DISPLAY_NAMES 一樣", () => {
  const py = read("src/twswing/sitenames.py");
  for (const [k, name] of Object.entries(PLAN_NAMES)) assert.ok(py.includes(`"${k}": "${name}"`), k);
});

test("之前選了已拿掉的配法：說明一次、不自動改、不寫內部理由", () => {
  for (const k of ["seventy", "all", "stocks"]) {
    const p = planInfo(k, {});
    assert.equal(p.key, k);
    assert.equal(p.legacy, true);
    assert.match(p.legacyNote, /已經取消/);
    assert.match(p.legacyNote, /沒有自動幫你改/);
    assert.doesNotMatch(p.legacyNote, /量化比長期多|附加的那份/);  // 輕-7：C 的內部理由不寫給使用者
    assert.equal(planInfo(k, {}, LEGACY_SEEN).legacyNote, "");
  }
  assert.deepEqual(planInfo("stocks").parts.map((x) => [x.bucket, Math.round(x.share * 100)]), [["量化", 70], ["量化", 30]]);
  assert.deepEqual(planInfo("all").parts.map((x) => x.bucket), ["量化"]);
});

test("舊使用者遷移：網站上沒存過配法、填過本金 → half，不再設成已拿掉的 stocks（中-3）", () => {
  assert.equal(migratedPlan(false, undefined), "half");
  assert.equal(migratedPlan(false, null), "half");
  assert.equal(migratedPlan(false, "seventy"), "seventy");  // 這台裝置之前自己選的：留著，提醒一次
  assert.equal(migratedPlan(false, "yolo"), "half");
  assert.equal(migratedPlan(true, undefined), null);  // 網站上存過：不動
  const s = read("frontend/src/settings.js");
  assert.ok(!s.includes('"stocks"'), "settings.js 不該再出現已拿掉的 stocks");
  assert.ok(s.includes('if (mp) { merged.plan = mp; dirty.add("plan"); }'));
  assert.match(s, /migratedPlan\(stored\.has\("plan"\), local\.plan\)/);
  assert.match(s, /"holdings_done"/);
});

// ---------- 其他 ----------

test("個股圖：規則型態畫訊號、模擬實驗畫模擬、ETF 規則狀態畫灰點「規則」，其他不畫", () => {
  const sig = [
    { date: "2026-12-05", status: "paper" },
    { date: "2026-12-01", status: "live" },
    { date: "2026-12-02", status: "removed" },
    { date: "2026-12-03" },
    { date: "2026-12-04", status: "rule" },
    { date: "2025-01-01", status: "live" },
  ];
  const dates = new Set(["2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04", "2026-12-05"]);
  assert.deepEqual(chartMarkers(sig, dates), [
    { time: "2026-12-01", status: "live", text: "訊號", color: "--on", shape: "arrowUp" },
    { time: "2026-12-04", status: "rule", text: "規則", color: "--muted", shape: "circle" },
    { time: "2026-12-05", status: "paper", text: "模擬", color: "--warn", shape: "arrowUp" },
  ]);
  assert.ok(!chartMarkers(sig, dates).some((m) => m.text === "買點"));
  assert.deepEqual(chartMarkers(undefined, dates), []);
  assert.equal(chartMarkers(sig).length, 4);
});

test("重新開始的確認框說清楚會怎樣", () => {
  const t = restartConfirm("1,000,000", "2026-12-18");
  assert.match(t, /1,000,000 元/);
  assert.match(t, /12\/18 起的紀錄/);
  assert.match(t, /開始的日子會跟模擬實驗不一樣/);
  assert.match(t, /最好不要按/);
  assert.match(restartConfirm("5", null), /開始那天起的紀錄/);
});

test("回測短標照 API 的 sources，不寫死（輕-5）", () => {
  assert.equal(backtestTag(undefined), "（修正前的算法）");
  assert.equal(backtestTag({ backtest: { engine: "legacy" } }), "（修正前的算法）");
  assert.equal(backtestTag({ backtest: { engine: "fixed" } }), "（修正後的算法）");
  assert.ok(!read("frontend/src/views/PaperView.vue").includes("（修正前的算法）</span>"));
});

test("資料暫停公告取代「晚上 8 點以後再看」", () => {
  const f = { datasets: { prices: { date: "2026-12-18" } }, expected: "2026-12-21", stale: true,
    notice: { text: "網站的每日資料更新暫停到 1 月。", data_paused: true } };
  assert.equal(noticeText(f), "網站的每日資料更新暫停到 1 月。");
  assert.equal(staleText(f), "網站的每日資料更新暫停到 1 月。");
  assert.doesNotMatch(staleText(f), /晚上 8 點/);
  const g = { ...f, notice: null };
  assert.equal(noticeText(g), "");
  assert.match(staleText(g), /晚上 8 點/);
  assert.equal(staleText({ ...g, stale: false, expected: "2026-12-18" }), "");
  // 公告本文不寫第 1 題那句（輕-2）
  assert.doesNotMatch(NOTICE.text, /那一題|00631L/);
});

test("策略回測頁：沒有「實際下單＝用真錢照做」，狀態 live 顯示「規則」，b1 列在代定設定、b6 不列（中-5；使用者 12/22：不要問有沒有照做）", () => {
  const v = read("frontend/src/views/DetailsView.vue");
  assert.ok(!v.includes("用真錢照做"));
  assert.ok(!v.includes("實際下單只有 QQQ"));
  assert.match(v, /const STATUS = \{ live: "規則",/);
  const hidden = v.match(/const HIDDEN = \[(.*)\];/)[1];
  assert.ok(!hidden.includes('"b1"') && hidden.includes('"b6"'));
  assert.ok(!v.includes("從登記日起 6 個月"));  // 輕-8：期限照每一列的登記日和到期日
});
