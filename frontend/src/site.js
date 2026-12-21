// 第七輪網站審查的前端判斷，全部是純函式（不 import api.js、不碰畫面），用 node --test 測：
// - 配法：只剩「現況」唯讀顯示，比例 1 月由使用者選；之前選了已拿掉配法的，提醒一次、不自動改
// - 第 1 題沒答（q1_mode＝wait）：規則轉進場時不新買 00631L，不出 0050→00631L 換檔
// - 持倉和賣出紀錄都是空的：先引導登記券商裡的庫存，不出買單
// - 「我的」紅點：和持倉頁一樣只算個股和美股（0050／00631L 的換檔在今天頁另外算）
// - 個股圖箭頭：實際下單＝買點、模擬實驗＝模擬（另一個顏色）
// - 模擬帳戶「用這個本金重新開始」的確認框文字

// 台股本金多少跟 ETF 換檔規則（00631L／0050 互換）、多少一直拿 0050。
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

export function planKey(plan) {
  return PLAN_W[plan] ? plan : CURRENT_PLAN;
}

// 「我的錢」裡台股的錢怎麼分：唯讀。names 是 API 帶的顯示名稱（status.DISPLAY_NAMES），讀不到就用 key。
export function planInfo(plan, names = {}, planNote = null) {
  const key = planKey(plan);
  const w = PLAN_W[key];
  const name = names[key] || key;
  const legacy = LEGACY_PLANS.includes(key);
  const stocksPart = key === "stocks" ? 1 - w.rule - w.base : 0;
  const parts = [
    { bucket: "長期", share: w.base, text: "一直拿的 0050，不看訊號" },
    { bucket: "量化", share: w.rule, text: "照 ETF 換檔規則在 0050 和 00631L 之間換" },
  ];
  if (stocksPart > 0) parts.push({ bucket: "量化", share: stocksPart, text: "個股（現在沒有實際下單的個股型態，先放現金）" });
  return {
    key,
    name,
    legacy,
    parts: parts.filter((p) => p.share > 0),
    current: `現況：${name}${legacy ? "（你之前選的）" : ""}。`,
    later: "比例 1 月由你選，在那之前網站照現況算，不會替你換。",
    legacyNote: legacy && planNote !== LEGACY_SEEN
      ? `你之前在網站選的配法是「${name}」。這個選項已經拿掉：量化比長期多，不符合「量化是附加的那份」。網站沒有自動幫你改，今天頁的數字照你原本選的算；比例 1 月由你選。`
      : "",
  };
}

// 真錢那一列：只寫使用者自己說的和日期，不算數字、不和任何方案比
export const REAL_MONEY = { said: "一半 00631L、一半 0050", when: "12/19 前後" };
export function realMoneyLine() {
  return `你說過（${REAL_MONEY.when}）：${REAL_MONEY.said}。`;
}

// 第 1 題沒答（wait）：規則是 00631L、但手上還沒有 00631L 時，新買的照 0050（先不新買 00631L）。
// 手上已經有 00631L 就照規則（不叫你賣，也不加買：見 blocksBuy）。讀不到 q1Mode 時當成 wait（保守）。
export function buyTarget(target, q1Mode, holds00631L) {
  if (target === "00631L" && (q1Mode ?? "wait") === "wait" && !holds00631L) return "0050";
  return target;
}

// 規則轉進場、但因為第 1 題沒答先不新買 00631L：今天頁顯示一段說明
export function entryHeld(target, q1Mode, holds00631L) {
  return target === "00631L" && buyTarget(target, q1Mode, holds00631L) !== target;
}

// 這張買單是不是新買 00631L、而且第 1 題沒答（換檔、1 月調回、本金缺口都一樣擋）
export function blocksBuy(id, q1Mode) {
  return id === "00631L" && (q1Mode ?? "wait") === "wait";
}

// 持倉是空的、也沒有任何賣出紀錄：網站不知道你券商裡有什麼，先登記，不出買單。
// 賣出紀錄讀不到時也當成不知道（不能當成「沒有」然後叫人買）。
export function needsRegister({ holdings, trades, tradesFailed = false }) {
  if ((holdings || []).length) return false;
  return tradesFailed || !(trades || []).length;
}

// 「我的」分頁的紅點：和持倉頁一樣，0050／00631L 不算（換檔照配法在今天頁算）
const ETFS = new Set(["0050", "00631L"]);
export function badgeCount(alerts) {
  return (alerts || []).filter((a) => !ETFS.has(a.stock_id)).length;
}

// 個股圖的箭頭：實際下單畫「買點」，模擬實驗畫「模擬」（另一個顏色）；其他的後端已經拿掉，這裡再保險一次
export function chartMarkers(signals, dates) {
  return (signals || [])
    .filter((s) => (!dates || dates.has(s.date)) && (s.status === "live" || s.status === "paper"))
    .sort((a, b) => (a.date < b.date ? -1 : a.date > b.date ? 1 : 0))
    .map((s) => ({ time: s.date, status: s.status, text: s.status === "paper" ? "模擬" : "買點",
      color: s.status === "paper" ? "--warn" : "--on" }));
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
