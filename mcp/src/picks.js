// 「今日候選」：把網站後端 /api/today 和 /api/freshness 的內容整理成一份給盤前信用的小名單。
// 純函式、不連網，mcp/test/picks.test.mjs 和 tests/test_mcp_picks.py 有測試。
//
// 只有 status 是 "ok" 時 picks 才會有股票。資料過期、沒收齊、休市、讀不到時 picks 一律是空的，
// 所以舊名單不會被當成今天的。持倉和持股規則不放進來。

// 證交所公告的休市日（平日）。網站自己也有一份（/api/today 的 calendar），兩份合起來用：
// 證交所的公開資料每年 12 月就換成明年的，網站那份可能漏掉今年最後幾天。
// 2026-12-25：證交所公告（行憲紀念日）；2027：https://openapi.twse.com.tw/v1/holidaySchedule/holidaySchedule
export const TW_CLOSED = [
  "2026-12-25", "2027-01-01", "2027-02-02", "2027-02-03", "2027-02-04", "2027-02-05", "2027-02-08", "2027-02-09",
  "2027-02-10", "2027-03-01", "2027-04-05", "2027-04-06", "2027-04-30", "2027-06-09", "2027-09-15", "2027-09-28",
  "2027-10-11", "2027-10-25", "2027-12-24", "2027-12-31",
];

const READY_HOUR = 20; // 和後端 trading_calendar.TW_READY 一樣：台北 20:00 以後應該要有當天的資料
const STATUS_TEXT = { live: "實際下單", paper: "模擬實驗" };
const WARNING_UNKNOWN = "注意股、處置股名單尚未更新完成，無法確認這檔有沒有列入";
const NOTE = "以上是網站依策略條件選出的候選股，不是買進建議。停損價是策略設定的，收盤價跌破才算。";

const shift = (day, n) => new Date(Date.parse(`${day}T00:00:00Z`) + n * 86400000).toISOString().slice(0, 10);
const md = (day) => `${Number(day.slice(5, 7))}/${Number(day.slice(8, 10))}`;

export function tradingDays(holidays) {
  const closed = new Set([...TW_CLOSED, ...(holidays ?? [])]);
  const open = (day) => ![0, 6].includes(new Date(`${day}T00:00:00Z`).getUTCDay()) && !closed.has(day);
  const move = (day, step) => {
    let d = shift(day, step);
    while (!open(d)) d = shift(d, step);
    return d;
  };
  return { open, next: (day) => move(day, 1), prev: (day) => move(day, -1) };
}

export function buildPicks(today, freshness, now = new Date()) {
  const taipei = new Date(now.getTime() + 8 * 3600000).toISOString();
  const day = taipei.slice(0, 10);
  const cal = tradingDays(today?.calendar?.tw_holidays);
  const dataDate = today?.ready ? today.date : null;
  const out = {
    status: "ok", message: "", for_date: null, data_date: dataDate, updated_at: today?.updated_at ?? null,
    picks: [], rules: [], market: null, etf_rule: null, note: NOTE,
  };
  const stop = (status, message) => ({ ...out, status, message });

  if (!dataDate) return stop("stale", "網站尚無資料，今日無候選股。");
  const expected = cal.open(day) && Number(taipei.slice(11, 13)) >= READY_HOUR ? day : cal.prev(day);
  if (dataDate < expected) {
    const failed = today.health?.failed_at ? "，上次更新失敗" : "";
    return stop("stale", `網站資料只更新到 ${md(dataDate)}，應該要到 ${md(expected)}${failed}，因此不列出名單。`);
  }
  if (!cal.open(day)) return stop("closed", `今天 ${md(day)} 台股休市，下一個交易日是 ${md(cal.next(day))}。`);
  if (!Array.isArray(freshness?.incomplete_days) || freshness.incomplete_days.includes(dataDate)) {
    return stop("incomplete", `${md(dataDate)} 的資料尚未更新完成，名單可能不正確，暫不列出。`);
  }

  out.for_date = dataDate < day ? day : cal.next(day);
  out.market = { text: today.light_text || null, score: today.score ?? null };
  out.etf_rule = today.etf_rule?.line ?? null;

  const patterns = Object.fromEntries((today.patterns ?? []).map((p) => [p.key, p]));
  const stocks = (today.picks ?? []).filter((p) => p.kind === "stock" && p.date === dataDate);
  const known = stocks.filter((p) => STATUS_TEXT[patterns[p.pattern]?.status]).sort((a, b) => a.rank - b.rank);
  if (stocks.length && !known.length) return stop("incomplete", "無法取得候選股的策略狀態，暫不列出。");

  out.rules = [...new Set(known.map((p) => p.pattern))].map((key) => ({
    name: patterns[key].name, state: STATUS_TEXT[patterns[key].status],
    since: patterns[key].experiment?.since ?? null, until: patterns[key].experiment?.until ?? null,
  }));
  out.picks = known.map((p) => ({
    rank: p.rank, code: p.stock_id, name: p.name ?? "", reason: p.reason, close: p.close ?? null, stop: p.stop ?? null,
    // listed＝被列入注意股或處置股；clear＝查過沒有；unknown＝名單沒收齊，不能當成沒有
    warning: p.attention ?? (p.attention_status === "clear" ? null : WARNING_UNKNOWN),
    warning_status: p.attention_status ?? (p.attention ? "listed" : "unknown"),
  }));
  if (!out.picks.length) return stop("no_picks", `依 ${md(dataDate)} 收盤資料，沒有符合條件的股票。`);
  out.message = `依 ${md(dataDate)} 收盤資料，${md(out.for_date)} 有 ${out.picks.length} 檔候選股。`;
  return out;
}

// 後端睡著（Render 免費版）或讀不到時的回覆，格式和 buildPicks 一樣
export function unavailable(message) {
  return {
    status: "unavailable", message, for_date: null, data_date: null, updated_at: null,
    picks: [], rules: [], market: null, etf_rule: null, note: NOTE,
  };
}
