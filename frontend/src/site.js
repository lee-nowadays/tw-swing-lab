// 第七輪網站審查的前端判斷，全部是純函式（不 import api.js、不碰畫面），用 node --test 測。
// .vue 只呼叫這裡，判斷不寫在 .vue 裡（.vue 本機沒辦法 build、沒辦法測）。
//
// 協調者裁定（12/21）：網站不對使用者的真錢做任何買賣或比例建議。使用者 12/26 放寬一塊：資產頁的風險線由網站訂（wealth.js PLAN；12/29 改成照他的現況），買賣照舊不說。
// - 登記的 0050／00631L 不出任何買賣卡（規則轉出場、換檔回滾、0050 缺口分批買、1 月調回都不出）；
//   改成一塊「ETF 換檔規則現在的狀態」資訊卡（etfRuleCard）。今天頁的賣出卡和買進卡最後都經過 dropRealMoneyEtf。
// - 持倉沒登記完（只看台股，ETF＋個股）：先登記，不出買單；按「台股都登記完了」之前都算沒登記完。
// - 代定事項的網站文字（T-decisions-v3 定稿）：後端讀 config/site_notice.json 帶過來；讀不到時用這裡的內建句
//   （和設定檔一字不差，node 測試核對）。

import { shortDay } from "./dates.js";

// ---------- 代定事項、頁首、你的真錢 ----------

// 頁首短句（「我的」底下每一頁都顯示；和 siteinfo.HEADER_SHORT 一樣）
export const HEADER_SHORT = "兩個 AI 審查角色代定，你回來可以改；這些都不是買賣建議。";
// 以下三句和 config/site_notice.json 的 decisions 一字不差（site.test.js 核對）
export const FALLBACK_HEADER = "你不在的時候，下面這些由兩個 AI 審查角色（交易員、分析師）先替你定，只用在網站模擬，你的真錢一塊都沒動。這些都不是買賣建議。";
export const FALLBACK_MONEY = "網站不會動你的錢，也不對你的真錢做任何買賣建議；資產頁的風險線是照你的現況幫你訂的，只拿來對照，不保證。模擬裡的停損線，你的真錢都沒有設。";
export const FALLBACK_A3 = "這題管的是你的真錢，我們沒有替你答，等你回來。";

// API 帶的 decisions（siteinfo.site_texts）→ 畫面用的；讀不到（舊後端、設定檔壞掉）就用內建的頁首、第 1 題、真錢三句
export function decisionsView(api) {
  const items = Array.isArray(api?.items) ? api.items.filter((x) => x && x.text) : [];
  if (items.length) {
    return { short: api.short || HEADER_SHORT, header: api.header || FALLBACK_HEADER, items,
      money: api.money || FALLBACK_MONEY, complete: true };
  }
  return {
    short: HEADER_SHORT, header: FALLBACK_HEADER, complete: false, money: FALLBACK_MONEY,
    items: [
      { key: "a3", title: "第 1 題（比例選好前要不要先買 00631L）", text: FALLBACK_A3, label: "沒有代定" },
      { key: "money", title: "你的真錢", text: FALLBACK_MONEY, label: "不是代定，是你說的" },
    ],
  };
}
// 這幾項講的是 1 月才上線的長期／量化模擬帳戶（方案 A／B／C、停損線、警戒線），現在網站上還沒有那一頁（審查中-1）
// 今天頁的代定清單只放跟你真錢有關的兩項；其他研究設定放在策略回測頁最下面（試用回報：註記太多）
export const TODAY_KEYS = ["a3", "money"];
export const LATER_KEYS = ["a1", "a2", "c", "alert"];
export const LATER_TEXT = "這一項是 1 月才上線的長期／量化模擬帳戶用的，現在網站上還沒有那一頁。";
export const laterNote = (key) => (LATER_KEYS.includes(key) ? LATER_TEXT : "");

// 某一項代定文字（放在對應的位置用）；沒有就回 null
export function decisionItem(api, key) {
  return decisionsView(api).items.find((x) => x.key === key) || null;
}

// 「你的真錢」那一塊：照定稿的 money 句（含「不含美股，如果有」），不算數字、不和任何方案比
export function realMoneyLine(api) {
  return decisionsView(api).money;
}

// ---------- ETF 換檔規則現在的狀態（只是資訊） ----------

export const RULE_NOT_ADVICE = "這是規則的狀態，不是對你真錢的建議。";
const md = (d) => (d ? `${Number(d.slice(5, 7))}/${Number(d.slice(8, 10))}` : "");

function ruleLine(target) {
  if (target === "00631L") return { state: "積極", line: "規則目前是積極狀態（規則的做法是拿 00631L）。" };
  if (target === "0050") return { state: "保守", line: "規則目前是保守狀態（規則的做法是拿 0050）。" };
  return { state: null, line: "規則目前的狀態讀不到。" };
}

// 後端的 etf_rule（siteinfo.etf_rule_state）優先；舊後端沒有就照 core.target 自己組。
// 只寫狀態、規則的做法是拿哪一檔、日期和附註；不寫買、賣、換、股數、比例。
export function etfRuleCard(api, target, date) {
  const r = api?.line ? { state: api.state ?? null, line: api.line } : ruleLine(target);
  const d = api?.line ? (api.date ?? date ?? null) : (date ?? null);
  return { title: "ETF 換檔規則現在的狀態", ...r, date: d,
    dateText: d ? `資料日期 ${md(d)}（收盤）` : "還沒有資料", note: RULE_NOT_ADVICE };
}

// 市場狀態那一列（台股 ETF）：一樣只寫規則的狀態，不寫「你的那份拿什麼」
export function twRuleWord(target) {
  if (target === "00631L") return "積極（規則拿 00631L）";
  if (target === "0050") return "保守（規則拿 0050）";
  return "讀不到";
}

// 買賣卡的最後一關（協調者裁定 12/21；第二批擴大）：網站不對你的真錢做任何買賣建議。
// 第一批只擋台股 0050／00631L；第二批起 QQQ／QLD／TQQQ（含「要買 QQQ（選做）」、跌破 200 日線賣出）、
// 台股和美股個股（停損、出場均線賣出、照規則的個股買進）也一律拿掉。你登記的持股改成「規則現在的狀態」（holdingRuleCards）。
// 只留不是買賣卡的（kind rule_state 這類資訊）。
export const REAL_MONEY_ETFS = new Set(["0050", "00631L"]);
export const QQQ_FAMILY = new Set(["QQQ", "QLD", "TQQQ"]);
const ORDER_KINDS = new Set(["alert", "etf", "stock", "swap", "rebal", "buy", "sell"]);
export function isOrderCard(c) {
  if (!c) return false;
  return ORDER_KINDS.has(c.kind) || c.action === "賣出" || c.action === "買進" || c.shares != null || Array.isArray(c.steps);
}
export function dropRealMoneyEtf(cards) {
  return (cards || []).filter((c) => !isOrderCard(c));
}
export const dropRealMoneyCards = dropRealMoneyEtf;

// ---------- 你登記的持股：規則現在的狀態（只是資訊） ----------

// 後端的 holding_rules（siteinfo.holding_rule_item）優先；舊後端只有 alerts（「…賣出放現金」）時，
// 把每一句裡講買賣的那一段拿掉、只留狀態。0050／00631L 不在這裡（看 ETF 換檔規則那張卡）。
export function holdingRuleCards(rules, legacyAlerts) {
  const src = Array.isArray(rules) ? rules : (legacyAlerts || []).map((a) => ({
    holding_id: a.holding_id, stock_id: a.stock_id, name: a.name, market: a.market === "us" ? "us" : "tw",
    close: a.close, pnl: a.pnl,
    lines: (a.messages || []).map((m) => m.split(/[，,]/).filter((x) => !/[買賣]/.test(x)).join("，")).filter(Boolean)
      .map((m) => `規則目前是：${m}。`.replace(/。。$/, "。")),
  }));
  return src
    .filter((r) => r && r.stock_id && !REAL_MONEY_ETFS.has(String(r.stock_id).toUpperCase()) && (r.lines || []).length)
    .map((r) => ({ key: `r${r.holding_id ?? r.stock_id}`, kind: "rule_state", holding_id: r.holding_id, stock_id: r.stock_id,
      name: r.name || "", market: r.market === "us" ? "us" : "tw", close: r.close ?? null, pnl: r.pnl ?? null,
      lines: r.lines.filter((l) => !/買進|賣出|賣掉|要買|要賣/.test(l)), note: RULE_NOT_ADVICE }))
    .filter((r) => r.lines.length);
}

// 美股 QQQ 200 日線規則的狀態（和 siteinfo.us_rule_state 同一套字，site.test.js 核對）
const pct1 = (x) => `${(Math.abs(x) * 100).toFixed(1)}%`;
export function usRuleCard(api, on, dist, band = 0.01, changed = false) {
  if (api?.line) return { title: "QQQ 200 日線規則現在的狀態", state: api.state ?? null, line: api.line, note: RULE_NOT_ADVICE };
  if (on == null) return { title: "QQQ 200 日線規則現在的狀態", state: null, line: "規則目前的狀態讀不到。", note: RULE_NOT_ADVICE };
  const state = on ? "持有" : "放現金";
  const where = dist == null ? "" : `（QQQ 在 200 日線${dist >= 0 ? "上" : "下"} ${pct1(dist)}）`;
  const near = dist != null && Math.abs(dist) < band ? "，在上下 1% 的緩衝內，規則先不換" : "";
  return { title: "QQQ 200 日線規則現在的狀態", state, line: `規則${changed ? "今天剛轉成" : "目前是"}${state}狀態${where}${near}。`,
    note: RULE_NOT_ADVICE };
}

// ---------- 今天要做的事（今天頁的標題、市場首頁的今天卡、「我的」紅點共用） ----------

// 只列要你看、要你決定的事；網站不對你的真錢出買賣卡，所以這裡不會有「買幾檔、賣幾檔」。
// 模擬實驗碰到條件是 Claude 看的（使用者 12/28），要他決定時 Claude 在對話裡說，不算進這裡和紅點。
export function todayTodo({ ready = true, registerKind = null, paused = false, stale = false, mine = [], riskUnread = false } = {}) {
  const items = [];
  if (registerKind) items.push({ key: "register", to: "/holdings",
    text: registerKind === "partial" ? "把券商裡的台股登記完，再按「台股都登記完了」" : "登記你券商裡現在有的台股" });
  items.push(...mine); // 持倉裡要看一下的（look.js holdingTodos）：分割還沒登記、碰到自己設的停損價
  const n = items.length;
  let headline;
  if (n) headline = `今天有 ${n} 件事要你看`;
  else if (!ready) headline = "還沒有資料";
  else if (riskUnread) headline = "讀不到現金和信貸，風險線這次沒比"; // 不能說沒事
  else if (paused) headline = "今天沒有要你看的事（資料更新暫停到 1 月）";
  else if (stale) headline = "資料沒有更新；今天沒有要你看的事";
  else headline = "今天沒有要你看的事";
  return { count: n, items, headline };
}

// 「我的」底下的分頁：今天放第一個，「我的」預設也到這頁（審查 M1）
export const ME_HOME = "/today";
export const ME_TABS = [
  ["/today", "今天"], ["/paper", "模擬帳戶"], ["/overnight", "隔日沖"], ["/holdings", "持倉"], ["/money", "資產"],
  ["/exposure", "部位分析"],
];
// Claude 看的，不在選單裡（full.js；網址還在）
export const CLAUDE_TABS = [["/details", "策略回測"], ["/forward", "模擬實驗"]];

// ---------- 持倉登記 ----------

// 只看台股（ETF＋個股），不看美股、不看賣出紀錄。done＝使用者按過「台股都登記完了」。
// 回傳 "empty"（台股一筆都沒有）、"partial"（有登記、但還沒按登記完）或 null（登記完了）。
export function registerState({ holdings, done = false }) {
  if (done === true) return null;
  const tw = (holdings || []).filter((h) => h && h.market !== "us");
  return tw.length ? "partial" : "empty";
}
export function needsRegister(args) {
  return registerState(args) !== null;
}
export function registerText(state) {
  if (state === "empty") return "照券商 App 的庫存，把每一檔台股（ETF 和個股）登記進來，都好了按「台股都登記完了」。";
  if (state === "partial") return "你已經登記了一部分台股，剩下的也登記好，再按「台股都登記完了」。";
  return "";
}
// 按「台股都登記完了」時的確認框
export function registerDoneConfirm(twCount) {
  return twCount > 0
    ? `你登記了 ${twCount} 筆台股。券商 App 裡的台股都登記了嗎？`
    : "你登記的台股是 0 筆。確定券商裡現在沒有任何台股？";
}

// ---------- 配法（網站算數字用的，不是給你真錢的比例） ----------

// 台股本金多少照 ETF 換檔規則（00631L／0050 互換）、多少一直拿 0050。
// 只有 half 是現況；seventy／all／stocks 是已拿掉的舊配法，只留著讓之前選了的人照原本的數字算（不自動改）。
export const PLAN_W = {
  half: { rule: 0.5, base: 0.5 },
  seventy: { rule: 0.7, base: 0.3 },
  all: { rule: 1, base: 0 },
  stocks: { rule: 0.7, base: 0 },
};
export const CURRENT_PLAN = "half";
export const LEGACY_PLANS = ["seventy", "all", "stocks"];
// 看過「舊配法已拿掉」說明後存進 settings.plan_note 的值（設定檔只是 JSON，不改資料庫結構）
export const LEGACY_SEEN = "r7-seen";
// API 沒帶 plan_names（舊後端）時用的名字，和 sitenames.DISPLAY_NAMES 一樣（site.test.js 核對）
export const PLAN_NAMES = {
  half: "一半照 ETF 換檔規則、一半一直拿 0050",
  seventy: "七成照 ETF 換檔規則、三成一直拿 0050",
  all: "全部照 ETF 換檔規則",
  stocks: "核心加衛星（七成 ETF 換檔規則＋三成個股）",
};

export function planKey(plan) {
  return PLAN_W[plan] ? plan : CURRENT_PLAN;
}

// 舊使用者遷移（settings.js）：網站上沒存過配法時，用這台裝置存的；兩邊都沒有就是現況 half。
// 以前把「填過本金、沒選過配法」的人設成 stocks（已拿掉），現在不會再產生舊配法。回傳 null＝不用改。
export function migratedPlan(serverHasPlan, localPlan) {
  if (serverHasPlan) return null;
  return PLAN_W[localPlan] ? localPlan : CURRENT_PLAN;
}

// 「我的錢」裡的配法：唯讀，只是網站算回測和風險數字用的假設。names 是 API 帶的顯示名稱。
export function planInfo(plan, names = {}, planNote = null) {
  const key = planKey(plan);
  const w = PLAN_W[key];
  const name = names[key] || PLAN_NAMES[key];
  const legacy = LEGACY_PLANS.includes(key);
  const stocksPart = key === "stocks" ? 1 - w.rule - w.base : 0;
  const parts = [
    { bucket: "長期", share: w.base, text: "一直拿 0050，不看訊號" },
    { bucket: "量化", share: w.rule, text: "ETF 換檔規則（規則在 0050 和 00631L 之間換）" },
  ];
  if (stocksPart > 0) parts.push({ bucket: "量化", share: stocksPart, text: "個股（現在沒有照規則每天算的個股型態，先放現金）" });
  return {
    key,
    name,
    legacy,
    parts: parts.filter((p) => p.share > 0),
    current: `網站算數字用的配法：${name}${legacy ? "（你之前在網站選的）" : ""}。`,
    later: "這是網站算數字用的假設；不是叫你照這個比例買，比例 1 月由你選。",
    legacyNote: legacy && planNote !== LEGACY_SEEN
      ? `你之前在網站選的配法是「${name}」。這個選項已經拿掉；網站沒有自動幫你改，下面的回測數字照你原本選的算。比例 1 月由你選。`
      : "",
  };
}

// 你登記的持股裡，收盤跌破規則那條均線的（停損價碰到的已經在 look.js holdingTodos）。還在線上的不用列
export function brokenLines(cards) {
  return (cards || []).map((c) => ({ ...c, lines: c.lines.filter((l) => /跌破這條線/.test(l)) })).filter((c) => c.lines.length);
}

// ---------- 其他 ----------

// 「我的」分頁的紅點：今天要你看的事有幾件（todayTodo）。以前是「幾檔該賣」，第二批起網站不出賣出提醒，
// alerts 不再算進紅點。
export function badgeCount(todo) {
  return Number.isInteger(todo?.count) ? todo.count : 0;
}

// 個股圖的標記：live＝照規則每天算的型態（藍「訊號」）、paper＝模擬實驗（琥珀「模擬」）、
// rule＝ETF 換檔規則的狀態（灰「規則」圓點，不是買點）；其他的後端已經拿掉，這裡再保險一次
const MARK = {
  live: { text: "訊號", color: "--on", shape: "arrowUp" },
  paper: { text: "模擬", color: "--warn", shape: "arrowUp" },
  rule: { text: "規則", color: "--muted", shape: "circle" },
};
export function chartMarkers(signals, dates) {
  return (signals || [])
    .filter((s) => (!dates || dates.has(s.date)) && MARK[s.status])
    .sort((a, b) => (a.date < b.date ? -1 : a.date > b.date ? 1 : 0))
    .map((s) => ({ time: s.date, status: s.status, ...MARK[s.status] }));
}

// 模擬帳戶「用這個本金重新開始」的確認框
export function restartConfirm(capitalText, startedOn) {
  const since = startedOn ? `${shortDay(startedOn)} ` : "開始那天"; // 去年開始的要看得到年份
  return `用 ${capitalText} 元重新開始？\n\n`
    + `・模擬帳戶會從下一次每天更新重來，${since}起的紀錄留在資料庫但不再顯示。\n`
    + "・網站帳戶的起點會跟模擬實驗登記的起點對不上，之後兩邊沒辦法直接對帳。\n"
    + "・模擬實驗還在跑的期間，最好不要按。\n\n"
    + "確定要重新開始嗎？";
}

// 回測數字旁邊的短標（PaperView）：照 API 的 sources，不寫死
export function backtestTag(sources) {
  return sources?.backtest?.engine === "fixed" ? "（修正後的算法）" : "（修正前的算法）";
}

// 台股每天更新的提示（使用者 12/23：分不出是壞了還是還沒公布）。排程是交易日 18:30，19:30、21:30 各補跑一次，
// 所以「最新應該是」那天的晚上 10 點以後還沒更新到，就是那晚的自動更新沒成功或沒有跑。
// nowTaipei：台北時間的 "YYYY-MM-DDTHH:MM"（測試用；沒給就用現在）。
export function twUpdateLine({ date, expected, failedAt = "", failedText = "", nowTaipei = null }) {
  const md = (d) => (d ? `${Number(d.slice(5, 7))}/${Number(d.slice(8, 10))}` : "—");
  const now = nowTaipei || new Date(Date.now() + 8 * 3600_000).toISOString().slice(0, 16);
  const next = "下一次自動更新是交易日晚上 6 點半";
  if (failedAt) return `台股自動更新沒成功（${failedText}）：現在看到的是 ${md(date)} 收盤的資料，最新應該是 ${md(expected)}。${next}。`;
  const overdue = expected && (now.slice(0, 10) > expected || now >= `${expected}T22:00`);
  if (overdue) return `台股 ${md(expected)} 晚上的自動更新沒有成功：現在看到的是 ${md(date)} 收盤的資料。${next}。`;
  return `台股 ${md(expected)} 的收盤資料還在更新：現在看到的是 ${md(date)} 收盤，晚上 10 點前會更新到。`;
}


// 最慘的連續 3、6、12 個月（plans.json 的 worst_windows；12/23 審查：只看日曆年會漏掉跨年、年中的大跌）。
// 舊的 plans.json 沒有這欄時退回「某年整年」。
export function worstText(p) {
  const w = p?.worst_windows;
  if (w && (w["3"] || w["12"])) {
    const part = (n) => (w[n] ? `連續 ${n} 個月最多跌 ${Math.abs(w[n].return * 100).toFixed(0)}%` : "");
    return [part("3"), part("6"), part("12")].filter(Boolean).join("、");
  }
  if (p?.worst_year) return `${p.worst_year.year} 年整年 ${(p.worst_year.return * 100).toFixed(0)}%`;
  return "";
}
