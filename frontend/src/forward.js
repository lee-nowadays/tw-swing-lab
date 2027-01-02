// 「前瞻檢查」頁的畫面資料（純函式，node --test 測）。資料從 /api/forward（後端 twswing.forwardsite.forward_view）。
// 這頁只寫每條檢查在看什麼、期限、還剩幾個交易日和狀態，不放任何回測或演練的績效數字（後端也不帶）。

const slash = (d) => (d ? d.replace(/-/g, "/") : "—");
const md = (d) => (d ? `${Number(d.slice(5, 7))}/${Number(d.slice(8, 10))}` : "—");

// 狀態 → 顏色（chip 的 class）：要他決定的、停住沒算的用醒目的顏色，過了用綠的，其他都是灰的
const TONE = { needs_user: "warn", expired: "warn", stale: "warn", fail: "warn", undetermined: "warn", pass: "on" };
const through = (x) => (!x.data_through ? "" : `資料日期 ${md(x.data_through)}${!x.provisional ? "" : x.formal_through ? `（${md(x.formal_through)} 之後是暫時結果）` : "（暫時結果）"}`);

export function experimentCard(x) {
  const period = `${md(x.since)} 到 ${slash(x.until)}${x.months ? `（${x.months} 個月）` : ""}`;
  const progress = (x.days_done == null && x.days_left == null) || x.days_left === 0 ? ""
    : `已進行 ${x.days_done ?? "—"} 個交易日，還剩 ${x.days_left ?? "—"} 個交易日${x.exact === false ? "（明年休市日還沒公布，先用平日計算）" : ""}`;
  const trades = x.trades ? `已完成 ${x.trades.done} 筆交易（期滿要 ${x.trades.need} 筆）` : "";
  return {
    id: x.id, name: x.name || x.id, chip: x.state_text || "", tone: TONE[x.state] || "muted",
    needsUser: x.needs_user === true, through: through(x), lines: x.lines || [], period, progress, trades, plain: x.plain || "", basis: x.basis || "",
    market: x.market === "us" ? "美股" : "台股",
  };
}

export function ruleCard(r) {
  return { id: r.id, name: r.name || r.id, chip: r.state_text || "", tone: TONE[r.state] || "muted",
    needsUser: r.needs_user === true, through: through(r), lines: r.lines || [], text: r.text || "" };
}

// 整頁：讀不到（舊後端沒有 /api/forward）就回 null，頁面顯示「讀不到」
export function forwardPage(api) {
  if (!api || !Array.isArray(api.experiments)) return null;
  return {
    intro: api.intro || "", disclosure: api.disclosure || "", startText: api.start_text || "自動檢查尚未啟用",
    placeholder: api.source !== "file",
    experiments: api.experiments.map(experimentCard),
    rules: (api.rules || []).map(ruleCard),
    checks: (api.checks || []).filter((c) => c && c.title && c.text),
    needsUser: Number.isInteger(api.needs_user) ? api.needs_user : 0,
  };
}

// 各頁「登記日、到期日」那一句（策略回測、模擬帳戶、今天頁的模擬訊號說明共用）
export function deadlineText(exp) {
  if (!exp?.since || !exp?.until) return "";
  return `模擬到 ${exp.until}`;
}
