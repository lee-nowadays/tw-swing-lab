// 第七輪網站第二批：前瞻檢查頁、「我的」預設到今天要做的事＋今天卡＋紅點、持股只顯示規則狀態（不出買賣卡）、
// QQQ 規則狀態、美股區（待你確認、QLD、研究中）、模擬帳戶帳本切換日、看不懂的詞
// node --test（不用裝任何套件）
import { test } from "node:test";
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { mkdtempSync, readFileSync, readdirSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { deadlineText, experimentCard, forwardPage, ruleCard } from "../src/forward.js";
import { GLOSSARY, JARGON, termsFor, termsIn } from "../src/terms.js";
import {
  CLAUDE_TABS, ME_HOME, ME_TABS, RULE_NOT_ADVICE, holdingRuleCards, todayTodo, usRuleCard,
} from "../src/site.js";

const root = new URL("../../", import.meta.url);
const read = (p) => readFileSync(new URL(p, root), "utf-8");
const template = (v) => v.slice(0, v.indexOf("<script"));
const VIEWS = readdirSync(new URL("frontend/src/views/", root)).filter((f) => f.endsWith(".vue"));

// ---------- 前瞻檢查（第 10 項） ----------

// 和後端 forwardsite.forward_view 佔位的樣子一樣（tests/test_r7_batch2.py 釘住後端那邊）
const API = {
  source: "placeholder", start_text: "自動檢查還沒接上", intro: "前瞻檢查：……", disclosure: "期滿……",
  checks: [{ key: "trades", title: "交易次數夠不夠", text: "期滿時要有至少 30 筆……" }, { key: "x", title: "", text: "" }],
  experiments: [
    { id: "breakout", name: "新高突破", market: "tw", since: "2026-12-18", until: "2027-12-17", months: 12, basis: "兩位代定延長成 12 個月（B1）",
      days_done: 1, days_left: 259, exact: false, state: "waiting", state_text: "自動檢查還沒接上", needs_user: false, plain: "新高突破（模擬，不是真錢）：……", trades: null },
    { id: "qld_vol", name: "QLD 波動度版", market: "us", since: "2026-12-18", until: "2027-06-17", months: 6, basis: "",
      days_done: 40, days_left: 80, exact: true, state: "needs_user", state_text: "碰到條件，等你決定", needs_user: true, plain: "", trades: { done: 3, need: 30 } },
  ],
  rules: [{ id: "etf", name: "ETF 換檔規則", state: "waiting", state_text: "自動檢查還沒接上", needs_user: false, text: "ETF 換檔規則：……網站不對你的真錢做任何買賣建議。" }],
  needs_user: 1,
};

test("前瞻檢查頁：期限、還剩幾個交易日、狀態；佔位時寫 自動檢查還沒接上", () => {
  const p = forwardPage(API);
  assert.equal(p.placeholder, true);
  assert.equal(p.startText, "自動檢查還沒接上");
  const [b, q] = p.experiments;
  assert.equal(b.period, "12/18 起，到 2027/12/17（12 個月）");
  assert.equal(b.progress, "已經過 1 個交易日，還有 259 個交易日（還不知道明年的國定假日，先照平日算）");
  assert.equal(b.chip, "自動檢查還沒接上");
  assert.equal(b.needsUser, false);
  assert.equal(b.market, "台股");
  assert.equal(q.period, "12/18 起，到 2027/06/17（6 個月）");
  assert.equal(q.progress, "已經過 40 個交易日，還有 80 個交易日");
  assert.equal(q.trades, "出場 3 筆（期滿要 30 筆）");
  assert.equal(q.tone, "warn");
  assert.equal(q.market, "美股");
  assert.equal(p.checks.length, 1);  // 沒標題、沒內容的不列
  assert.equal(p.needsUser, 1);
  assert.equal(p.rules[0].text, API.rules[0].text);
});

test("前瞻檢查頁：舊後端沒有 /api/forward 就回 null；格式化不加任何百分比", () => {
  assert.equal(forwardPage(null), null);
  assert.equal(forwardPage({}), null);
  const text = JSON.stringify(forwardPage(API));
  assert.ok(!text.includes("%"));
  assert.deepEqual(ruleCard({ id: "qqq_200ma" }).chip, "");
  assert.equal(experimentCard({ id: "x" }).progress, "");
});

test("期限那一句（策略回測、模擬帳戶共用）照 API，不寫死 6 個月", () => {
  assert.equal(deadlineText({ since: "2026-12-18", until: "2027-12-17", months: 12 }), "模擬到 2027-12-17");
  assert.equal(deadlineText(null), "");
  for (const f of ["DetailsView.vue"]) {
    const v = read(`frontend/src/views/${f}`);
    assert.match(v, /deadlineText\(/, f);
    assert.ok(!/experiment\.since \}\} 登記，\{\{ [a-z.]*experiment\.until/.test(v), f);
  }
  assert.ok(!read("frontend/src/views/TodayView.vue").includes("6 個月的前瞻"));
});

test("ForwardView.vue 只呼叫 forward.js、沒有自己算數字", () => {
  const v = read("frontend/src/views/ForwardView.vue");
  assert.match(v, /forwardPage\(await getForward\(fresh\)\)/);
  assert.match(v, /<Terms /);
  assert.ok(!/pct\(|toFixed|\* 100/.test(v));
  // 12/28 起是 Claude 看的：自己一頁、不在選單，也不放在模擬帳戶頁裡
  assert.match(read("frontend/src/main.js"), /\{ path: "\/forward", component: \(\) => import\("\.\/views\/ForwardView\.vue"\)/);
  assert.ok(!read("frontend/src/views/PaperView.vue").includes("ForwardView"));
});

// ---------- 「我的」預設、MeTabs、今天卡、紅點（第 7 項） ----------

test("「我的」預設到今天，MeTabs 第一個是今天，Claude 看的不在選單裡", () => {
  assert.equal(ME_HOME, "/today");
  assert.deepEqual(ME_TABS.map((t) => t[0]), ["/today", "/paper", "/overnight", "/holdings", "/money", "/exposure"]);
  assert.deepEqual(CLAUDE_TABS.map((t) => t[0]), ["/details", "/forward"]);
  assert.equal(ME_TABS[0][1], "今天"); // 12/24：短一點，手機六個分頁才放得下
  const app = read("frontend/src/App.vue");
  assert.match(app, /<RouterLink :to="ME_HOME"/);
  assert.ok(!app.includes('to="/paper"'));
  assert.match(app, /\[\.\.\.ME_TABS, \.\.\.CLAUDE_TABS\]\.some\(/);
  assert.match(app, /const t = await loadTodo\(\); if \(t\) todoCount\.value = badgeCount\(t\)/);
  assert.ok(!app.includes("該賣"));
  assert.match(read("frontend/src/components/MeTabs.vue"), /const tabs = full\.on \? \[\.\.\.ME_TABS, \.\.\.CLAUDE_TABS\] : ME_TABS;/);
});

test("今天要做的事：只列要你看、要你決定的事，沒有買賣", () => {
  const none = todayTodo({});
  assert.deepEqual([none.count, none.headline], [0, "今天沒有要你看的事"]);
  assert.equal(todayTodo({ paused: true }).headline, "今天沒有要你看的事（資料更新暫停到 1 月）");
  assert.equal(todayTodo({ stale: true }).headline, "資料沒有更新；今天沒有要你看的事");
  assert.equal(todayTodo({ ready: false }).headline, "還沒有資料");
  const all = todayTodo({ registerKind: "empty", legacyNote: "x", forwardNeeds: 2, paused: true });
  assert.equal(all.count, 1); // 模擬實驗、舊配法是 Claude 看的（使用者 12/28），不算進來也不亮紅點
  assert.equal(all.headline, "今天有 1 件事要你看");
  assert.deepEqual(all.items.map((x) => [x.key, x.to]), [["register", "/holdings"]]);
  assert.equal(todayTodo({ registerKind: "partial" }).items[0].text, "把券商裡的台股登記完，再按「台股都登記完了」");
  for (const t of [none, all]) {
    const s = JSON.stringify(t);
    assert.ok(!/買|賣/.test(s), s);
  }
});

test("市場首頁的今天卡、紅點、今天頁標題都用同一個 todayTodo", () => {
  const m = read("frontend/src/views/MarketView.vue");
  assert.match(m, /loadTodo\(\)\.then\(\(t\) => \(todo\.value = t\)\)/);
  assert.match(m, /<RouterLink v-if="todo\?\.count" to="\/today" class="card todaycard has"/);
  assert.ok(!m.includes("檔該賣"));
  const t = read("frontend/src/views/TodayView.vue");
  assert.match(t, /const todo = computed\(\(\) => todayTodo\(\{/);
  assert.match(t, /\{\{ todo\.headline \}\}/);
  const todo = read("frontend/src/todo.js");
  assert.match(todo, /return todayTodo\(\{/);
  // 讀不到持倉時不算成「沒登記」，也不說「今天沒有要你看的事」（回 null，今天卡不顯示、紅點不變）
  assert.match(todo, /h\.status !== "fulfilled"[^\n]*return null/);
});

// ---------- 持股：規則現在的狀態（協調者裁定擴大） ----------

test("持股規則狀態：後端 holding_rules 照用，0050／00631L 不列，講買賣的句子一律不留", () => {
  const rules = [
    { holding_id: 1, stock_id: "2330", name: "台積電", market: "tw", lines: ["你設的停損價 500：規則目前是沒碰到（收盤 1000 還在停損價之上）。"], close: 1000, pnl: 0.1 },
    { holding_id: 2, stock_id: "QLD", market: "us", lines: ["QQQ 200 日線規則目前是放現金狀態（QQQ 在 200 日線下 2.0%），規則的做法是不拿 QLD、放現金。"] },
    { holding_id: 3, stock_id: "0050", market: "tw", lines: ["x"] },
    { holding_id: 4, stock_id: "2317", market: "tw", lines: ["收盤跌破 20 日線，賣出"] },
  ];
  const c = holdingRuleCards(rules, [{ holding_id: 9, stock_id: "9999", messages: ["跌破停損，賣出"] }]);
  assert.deepEqual(c.map((x) => x.stock_id), ["2330", "QLD"]);  // 有 holding_rules 就不看舊的 alerts
  assert.ok(c.every((x) => x.kind === "rule_state" && x.note === RULE_NOT_ADVICE && x.shares === undefined && x.steps === undefined));
});

test("舊後端只有 alerts：轉成規則狀態，把講買賣的那一段拿掉", () => {
  const alerts = [
    { holding_id: 5, stock_id: "QQQ", market: "us", messages: ["QQQ 收盤跌破 200 日線（-2.0%），QQQ 賣出放現金"], close: 400 },
    { holding_id: 6, stock_id: "2330", messages: ["收盤 95 跌破你設的停損價 97"] },
    { holding_id: 7, stock_id: "00631L", messages: ["00631L 換成 0050"] },
    { holding_id: 8, stock_id: "2317", messages: ["賣出"] },
  ];
  const c = holdingRuleCards(undefined, alerts);
  assert.deepEqual(c.map((x) => [x.stock_id, x.market, x.lines]), [
    ["QQQ", "us", ["規則目前是：QQQ 收盤跌破 200 日線（-2.0%）。"]],
    ["2330", "tw", ["規則目前是：收盤 95 跌破你設的停損價 97。"]],
  ]);
  assert.deepEqual(holdingRuleCards(undefined, undefined), []);
});

test("QQQ 200 日線規則的狀態：和後端 siteinfo.us_rule_state 一字不差，沒有買賣", () => {
  // 這三句和 tests/test_r7_batch2.py 的 test_us_rule_state_is_information_only 一樣
  assert.equal(usRuleCard(null, true, 0.03).line, "規則目前是持有狀態（QQQ 在 200 日線上 3.0%）。");
  assert.equal(usRuleCard(null, false, -0.02, 0.01, true).line, "規則今天剛轉成放現金狀態（QQQ 在 200 日線下 2.0%）。");
  assert.equal(usRuleCard(null, true, 0.004).line, "規則目前是持有狀態（QQQ 在 200 日線上 0.4%），在上下 1% 的緩衝內，規則先不換。");
  assert.equal(usRuleCard(null, null, null).line, "規則目前的狀態讀不到。");
  assert.equal(usRuleCard({ state: "持有", line: "後端的句子" }, false, -0.5).line, "後端的句子");
  for (const on of [true, false]) {
    const r = usRuleCard(null, on, on ? 0.02 : -0.02);
    assert.ok(!/買|賣/.test(r.line) && r.note === RULE_NOT_ADVICE);
  }
  const siteinfo = read("src/twswing/siteinfo.py");
  assert.match(siteinfo, /"title": "QQQ 200 日線規則現在的狀態"/);
  assert.match(siteinfo, /，在上下 1% 的緩衝內，規則先不換/);
});

test("持倉頁不再標「該賣」「換檔中」，改寫規則的狀態；整個前端沒有「該賣」", () => {
  const h = read("frontend/src/views/HoldingsView.vue");
  for (const gone of ["該賣", "換檔中", "alertIds", "swapFrom", "提醒賣出", "會叫你另外拿", "（建議）"]) assert.ok(!h.includes(gone), gone);
  // 12/22 使用者：持倉頁只留明細和加總，規則狀態只在今天頁
  assert.ok(!h.includes("holdingRuleCards"));
  for (const f of VIEWS) assert.ok(!template(read(`frontend/src/views/${f}`)).includes("該賣"), f);
});

// ---------- 美股區（第 13 項） ----------

// 使用者 12/22 說過不要問有沒有照做，網站上也沒有地方可以回答，所以標籤和「待你確認」都不顯示（全文在 docs/decided-settings.md）；
// QLD 沒有模擬帳戶的說明（後端 s.note）收進「這些美股規則怎麼做」
test("策略回測頁美股區：不問 QQQ 有沒有照做、QLD 說清楚沒有模擬帳戶、研究中的接後端", () => {
  const v = read("frontend/src/views/DetailsView.vue");
  assert.match(v, /次。\{\{ s\.note \}\}<\/p>/);
  assert.match(v, /v-for="r in usResearch"/);
  assert.match(v, /v-for="r in research"/);
  assert.ok(!v.includes("建議部位") && !v.includes("模擬帳戶每天照跑」") && !v.includes("今天 {{ Math.round"));
  assert.match(read("src/twswing/siteinfo.py"), /沒有含成本的模擬帳戶/);
  assert.ok(!/s\.confirm|待你確認|你說有照做/.test(template(v)));
});

// ---------- 模擬帳戶（第 5、15 項） ----------

test("模擬帳戶：帳本切換日、不寫第幾輪只寫哪天開始和本金（12/22）、回測數字拿掉、成本說明照修正版", () => {
  const v = read("frontend/src/views/PaperView.vue");
  assert.match(v, /ledgerNoteOf\(acc\.value\)/);
  assert.ok(!v.includes("PAPER_CHOICE_NOTE"));
  assert.doesNotMatch(v, /config\.round/);
  assert.match(v, /\{\{ shortDay\(started\) \}\} 開始・本金/);
  assert.doesNotMatch(v, /回測每年平均|backtestTag/);
  assert.ok(!v.includes("打 6 折"));
  assert.match(v, /零股每邊另外多算 0\.2%/);
});

// ---------- 看不懂的詞（第 15 項） ----------

test("每個專業詞都有白話；每一頁模板裡出現的專業詞，那一頁的 Terms 都有列到（或自己的詞彙 dt 有寫）", () => {
  for (const k of JARGON) assert.ok(GLOSSARY[k], k);
  assert.deepEqual(termsFor(["Beta", "不存在"]).map((x) => x.term), ["Beta"]);
  assert.deepEqual(termsIn("RSI 不算、RS 算、Beta"), ["Beta", "RS"].filter((k) => JARGON.includes(k)).sort((a, b) => JARGON.indexOf(a) - JARGON.indexOf(b)));
  for (const f of VIEWS) {
    const v = read(`frontend/src/views/${f}`);
    const tpl = template(v).replace(/<!--[\s\S]*?-->/g, "");
    const used = termsIn(tpl.replace(/<Terms [^>]*>/g, ""));
    const m = v.match(/<Terms :keys="\[([^\]]*)\]"/);
    const keys = m ? [...m[1].matchAll(/'([^']+)'/g)].map((x) => x[1]) : [];
    const dts = [...tpl.matchAll(/<dt>([^<]+)<\/dt>/g)].map((x) => x[1]).join("|");
    const miss = used.filter((k) => !keys.includes(k) && !dts.includes(k));
    assert.deepEqual(miss, [], `${f} 用了 ${miss.join("、")} 沒有白話`);
    for (const k of keys) assert.ok(GLOSSARY[k], `${f} 的 Terms 列了詞彙表沒有的 ${k}`);
    if (m) assert.match(v, /import Terms from "\.\.\/components\/Terms\.vue";/, f);
  }
  const ex = read("frontend/src/views/ExposureView.vue");
  assert.match(ex, /大盤跌 10%，大約少/); // 12/22 獨立審查：和今天頁同一個算法（槓桿 ETF 算 2 倍）
  assert.match(ex, /一年大約上下晃多少（年化波動）/);
});

// ---------- .vue 的 <script setup> 語法 ----------

test("這一批改過的 .vue，<script setup> 都過 node --check", () => {
  const dir = mkdtempSync(join(tmpdir(), "vuecheck-"));
  for (const f of ["views/TodayView.vue", "views/ForwardView.vue", "views/DetailsView.vue", "views/PaperView.vue",
    "views/HoldingsView.vue", "views/MarketView.vue", "views/ExposureView.vue", "views/ScreenView.vue", "views/StockView.vue",
    "components/MeTabs.vue", "components/Terms.vue", "App.vue"]) {
    const v = read(`frontend/src/${f}`);
    const s = v.slice(v.indexOf("<script setup>") + "<script setup>".length, v.indexOf("</script>"));
    const p = join(dir, f.replace(/\//g, "_") + ".mjs");
    writeFileSync(p, s);
    execFileSync(process.execPath, ["--check", p]);
  }
});
