// 第七輪網站審查的前端判斷，全部是純函式（不 import api.js、不碰畫面），用 node --test 測。
// .vue 只呼叫這裡，判斷不寫在 .vue 裡（.vue 本機沒辦法 build、沒辦法測）。
//
// 協調者裁定（12/21）：網站不對使用者的真錢做任何買賣或比例建議。
// - 登記的 0050／00631L 不出任何買賣卡（規則轉出場、換檔回滾、0050 缺口分批買、1 月調回都不出）；
//   改成一塊「ETF 換檔規則現在的狀態」資訊卡（etfRuleCard）。今天頁的賣出卡和買進卡最後都經過 dropRealMoneyEtf。
// - 持倉沒登記完（只看台股，ETF＋個股）：先登記，不出買單；按「台股都登記完了」之前都算沒登記完。
// - 代定事項的網站文字（T-decisions-v3 定稿）：後端讀 config/site_notice.json 帶過來；讀不到時用這裡的內建句
//   （和設定檔一字不差，node 測試核對）。

// ---------- 代定事項、頁首、你的真錢 ----------

// 頁首短句（「我的」底下每一頁都顯示；和 siteinfo.HEADER_SHORT 一樣）
export const HEADER_SHORT = "兩個 AI 審查角色代定，你回來可以改；這些都不是買賣建議。";
// 以下三句和 config/site_notice.json 的 decisions 一字不差（site.test.js 核對）
export const FALLBACK_HEADER = "你不在的時候，下面這些由兩個 AI 審查角色（交易員、分析師）先替你定，只用在網站模擬，你的真錢一塊都沒動。這些都不是買賣建議。";
export const FALLBACK_MONEY = "你說過：一半 00631L、一半 0050（不含美股，如果有）。網站不會動你的錢，也不對你的真錢做任何買賣或比例建議；模擬裡的停損線，你的真錢都沒有設。";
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
  if (target === "00631L") return { state: "進場", line: "規則目前是進場狀態（規則的做法是拿 00631L）。" };
  if (target === "0050") return { state: "出場", line: "規則目前是出場狀態（規則的做法是拿 0050）。" };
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
  if (target === "00631L") return "進場（規則拿 00631L）";
  if (target === "0050") return "出場（規則拿 0050）";
  return "讀不到";
}

// 今天頁的賣出卡、買進卡最後都過這一關：台股的 0050／00631L 一律拿掉（不管是換檔、回滾、調回、缺口，
// 還是 API 帶來的持倉警示）。美股、個股照舊。
export const REAL_MONEY_ETFS = new Set(["0050", "00631L"]);
export function dropRealMoneyEtf(cards) {
  return (cards || []).filter((c) => c.market === "us" || !REAL_MONEY_ETFS.has(String(c.stock_id).toUpperCase()));
}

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
  if (state === "empty") return "網站還不知道你券商裡有什麼。照券商 App 裡的庫存，把每一檔台股（ETF 和個股）的股數和成本登記到持倉；都登記好了按「台股都登記完了」。在那之前，這頁不會算要買什麼。";
  if (state === "partial") return "你已經登記了一部分台股。照券商 App 裡的庫存登記完，再按「台股都登記完了」；在那之前，這頁不會算要買什麼。";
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
    later: "這只是網站算回測和風險數字的假設，不是給你真錢的比例建議；比例 1 月由你選。",
    legacyNote: legacy && planNote !== LEGACY_SEEN
      ? `你之前在網站選的配法是「${name}」。這個選項已經拿掉；網站沒有自動幫你改，下面的回測數字照你原本選的算。比例 1 月由你選。`
      : "",
  };
}

// ---------- 其他 ----------

// 「我的」分頁的紅點：和持倉頁一樣，0050／00631L 不算（後端也不再對它們發提醒）
export function badgeCount(alerts) {
  return (alerts || []).filter((a) => !REAL_MONEY_ETFS.has(a.stock_id)).length;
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
  const since = startedOn ? `${Number(startedOn.slice(5, 7))}/${Number(startedOn.slice(8, 10))} ` : "開始那天";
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
