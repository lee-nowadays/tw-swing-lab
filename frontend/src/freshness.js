// 資料新鮮度（/api/freshness）：全站共用，載入一次。讀不到就當作沒有，不影響其他東西。
import { api, onFresh } from "./api.js";

let p = null;
onFresh(() => { p = null; });
export function getFreshness(fresh = false) {
  if (fresh || !p) p = api.get("/freshness").catch((e) => { p = null; throw e; });
  return p;
}

const md = (s) => (s ? `${Number(s.slice(5, 7))}/${Number(s.slice(8, 10))}` : "—");

// 資料暫停公告（config/site_notice.json，後端只在資料還停在舊的那天時才給）：有公告就用公告，
// 不再說「晚上 8 點以後再打開看看」（暫停期間每天都不會更新）
export function noticeText(f) {
  return f?.notice?.text || "";
}

// 價格資料比「現在應該要有的那天」舊：回傳一句話，沒過期回傳空字串；有暫停公告時回傳公告
export function staleText(f) {
  if (!f) return "";
  if (noticeText(f)) return noticeText(f);
  const got = f.datasets?.prices?.date;
  if (!got) return f.expected ? `還沒有收盤資料，應該已有 ${md(f.expected)} 的收盤資料。` : "";
  if (!(f.stale || (f.expected && got < f.expected))) return "";
  return `資料停在 ${md(got)}，應該已有 ${md(f.expected)} 的收盤資料。每天的更新可能沒跑完，晚上 8 點以後再打開看看。`;
}

// 有哪幾天的資料還沒收齊（來源失敗或家數太少）
export function incompleteText(f) {
  const days = f?.incomplete_days || [];
  if (!days.length) return "";
  return `${days.map(md).join("、")} 的資料還沒收齊，模擬帳戶和組合先停在前一天，補齊後會自動補上。`;
}

// 月營收收了幾家：{ month: "2026-11", reported, prev_reported, expected, deadline, status, complete }
// expected 是上市櫃普通股家數；公司要在次月 10 日前公布，之前算「公布中」
export function revenueText(rv) {
  if (!rv || rv.reported == null) return "";
  const n = (x) => Number(x).toLocaleString("zh-TW");
  const m = rv.month ? `${Number(String(rv.month).slice(5, 7))} 月營收` : "營收";
  const base = rv.expected != null ? `（上市櫃普通股約 ${n(rv.expected)} 家）` : rv.prev_reported != null ? `／上月 ${n(rv.prev_reported)} 家` : "";
  const tail = rv.status === "publishing" || rv.complete == null && rv.deadline
    ? `，公布中（${md(rv.deadline)} 前公布完）`
    : rv.complete === false ? "，還沒收齊" : "";
  return `${m}已收 ${n(rv.reported)} 家${base}${tail}`;
}

// 歷史資料天數不夠：「資料累積中（還差 N 天）」；夠了回傳空字串
export function accumText(have, need) {
  return have >= need ? "" : `資料累積中（還差 ${need - Math.max(0, have || 0)} 天）`;
}

// 某一頁自己的資料日（例如選股表）比應該要有的那天舊：一句話；沒過期回傳空字串
export function staleLine(date, expected, what = "這頁的資料") {
  if (!date || !expected || String(date).slice(0, 10) >= String(expected).slice(0, 10)) return "";
  return `${what}停在 ${md(String(date))}，最新應該是 ${md(String(expected))}，還沒更新到。`;
}

// 選股表「今天 %」那一欄的標題：股價已經有比它新的一天，就寫它是哪一天的
export function pctHead(date, f) {
  const now = [f?.expected, f?.datasets?.prices?.date].filter(Boolean).map((d) => String(d).slice(0, 10)).sort().at(-1);
  return date && now && String(date).slice(0, 10) < now ? `${md(String(date))} %` : "今天 %";
}
// 三大法人比這份資料（date）慢：外資、投信的 5 日和連買天數只算到比較早那天，要說；沒有慢回傳空字串
export function instLag(f, date) {
  const got = f?.datasets?.institutional?.date;
  return got && date && got < date ? `法人的數字算到 ${md(got)}，${md(date)} 的還沒收到。` : "";
}
// 「從哪天起才是全市場」那句的檔數：用那天之後最多的一天，最新一天沒收齊時才不會寫成 0 檔
export const fullCoverage = (coverage, from) => Math.max(...coverage.slice(from));

// 月營收還沒收齊（公布中也算）的提醒：revenueText 那句話；收齊了回傳空字串
export function revenueNote(rv) {
  return rv && (rv.complete === false || rv.status === "publishing") ? revenueText(rv) : "";
}

// 部位分析：月營收還沒收齊時，持有的普通股裡哪幾檔還沒有最新那個月的數字（沒有就不會提醒年減，要說一聲）
export function revenueWaiting(rows, revMonth, rv) {
  if (!revMonth || !revenueNote(rv)) return "";
  const wait = rows.filter((x) => x.ind && x.ind !== "ETF" && x.rv == null).map((x) => `${x.id} ${x.n || ""}`.trim());
  return wait.length ? `${wait.join("、")} 還沒有 ${revMonth % 100} 月營收，這裡先不會提醒年減。` : "";
}

// 三大法人近 5 天裡有沒收齊的日子（那天的數字是空的）：一句話；都收齊了回傳空字串
export function flowGapText(dates, v) {
  if (!dates || !v) return "";
  const days = dates.slice(-5).filter((d, i) => v.slice(-5)[i] == null);
  return days.length ? `${days.map(md).join("、")} 的三大法人資料還沒收齊，那天先空著；近 5 日和連買天數只算收齊的日子。` : "";
}
