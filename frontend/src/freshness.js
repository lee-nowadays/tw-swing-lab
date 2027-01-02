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
  if (!got) return f.expected ? `尚無 ${md(f.expected)} 收盤資料。` : "";
  if (!(f.stale || (f.expected && got < f.expected))) return "";
  return `資料更新至 ${md(got)}，${md(f.expected)} 尚未更新。今天可能還沒更新完，請晚上 8 點後再看。`;
}

// 有哪幾天的資料還沒收齊（來源失敗或家數太少）
export function incompleteText(f) {
  const days = f?.incomplete_days || [];
  if (!days.length) return "";
  return `${days.map(md).join("、")} 資料不完整，模擬帳戶暫停在前一天，補齊後會自動更新。`;
}

// 月營收收了幾家：{ month: "2026-11", reported, prev_reported, expected, deadline, status, complete }
// expected 是上市櫃普通股家數；公司要在次月 10 日前公布，之前算「公布中」
export function revenueText(rv) {
  if (!rv || rv.reported == null) return "";
  const n = (x) => Number(x).toLocaleString("zh-TW");
  const m = rv.month ? `${Number(String(rv.month).slice(5, 7))} 月營收` : "營收";
  const base = rv.expected != null ? `（上市櫃普通股約 ${n(rv.expected)} 家）` : rv.prev_reported != null ? `／上月 ${n(rv.prev_reported)} 家` : "";
  const tail = rv.status === "publishing" || rv.complete == null && rv.deadline
    ? `，陸續公布中（${md(rv.deadline)} 前公布）`
    : rv.complete === false ? "，資料不完整" : "";
  return `${m}已有 ${n(rv.reported)} 家資料${base}${tail}`;
}

// 歷史資料天數不夠：「資料累積中（還差 N 天）」；夠了回傳空字串
export function accumText(have, need) {
  return have >= need ? "" : `資料累積中（還差 ${need - Math.max(0, have || 0)} 天）`;
}

// 某一頁自己的資料日（例如選股表）比應該要有的那天舊：一句話；沒過期回傳空字串
export function staleLine(date, expected, what = "本頁資料") {
  if (!date || !expected || String(date).slice(0, 10) >= String(expected).slice(0, 10)) return "";
  return `${what}更新至 ${md(String(date))}，${md(String(expected))} 尚未更新。`;
}

// 選股表「1 日 %」那一欄的標題：股價已經有比它新的一天，就寫它是哪一天的
export function pctHead(date, f) {
  const now = [f?.expected, f?.datasets?.prices?.date].filter(Boolean).map((d) => String(d).slice(0, 10)).sort().at(-1);
  return date && now && String(date).slice(0, 10) < now ? `${md(String(date))}\n漲跌%` : "1日\n漲跌%";
}
// 三大法人比這份資料（date）慢：外資、投信的 5 日和連買天數只算到比較早那天，要說；沒有慢回傳空字串
export function instLag(f, date) {
  const got = f?.datasets?.institutional?.date;
  return got && date && got < date ? `法人買賣超更新至 ${md(got)}，${md(date)} 尚未更新。` : "";
}
// 「從哪天起才是全市場」那句的檔數：用那天之後最多的一天，最新一天沒收齊時才不會寫成 0 檔
export const fullCoverage = (coverage, from) => Math.max(...coverage.slice(from));

// 月營收還沒收齊（公布中也算）的提醒：revenueText 那句話；收齊了回傳空字串
export function revenueNote(rv) {
  return rv && (rv.complete === false || rv.status === "publishing") ? revenueText(rv) : "";
}

// 公布期間還沒公布的公司，後端先給上個月的（rvm＝那一列是哪個月）：寫在數字旁邊
export const priorTag = (r) => (r?.rvm ? `（${r.rvm % 100} 月）` : "");

// 選股頁營收欄、「營收創新高」上面那句。onlyNew＝這張表只列已經公布最新那個月的（兩個月的創高名單不混在一起）
export function revenueCaveat(rv, revMonth, onlyNew) {
  const m = revMonth ? `${Math.floor(revMonth / 100)}-${String(revMonth % 100).padStart(2, "0")}` : null;
  const note = revenueNote(rv && { ...rv, month: m });
  if (!note) return "";
  if (!rv.prior_month) return `${note}，尚未公布的公司${onlyNew ? "不列出" : "營收欄是空白"}。`;
  const old = rv.prior_month % 100;
  return onlyNew ? `${note}。這裡只列已公布 ${revMonth % 100} 月營收的公司，${old} 月營收創新高名單請看市場頁「月營收」。`
    : `${note}。尚未公布的公司顯示 ${old} 月營收，並標示月份。`;
}

// 市場頁：新的月份公布完之前，統計整份留在上個月（R.pending 是新的月份收了幾家）
export function revenueSettled(R) {
  if (!R?.pending) return "";
  return `全部公布前，下面的比例、中位數和名單用 ${R.latest_month % 100} 月營收計算（${Number(R.reported_common).toLocaleString("zh-TW")} 家${R.complete === false ? "，資料不完整" : ""}）。`;
}

// 部位分析：月營收還沒收齊時，持有的普通股裡哪幾檔還沒有最新那個月的數字（先看上個月的，或沒有就不會提醒年減，要說一聲）
export function revenueWaiting(rows, revMonth, rv) {
  if (!revMonth || !revenueNote(rv)) return "";
  const names = (f) => rows.filter((x) => x.ind && x.ind !== "ETF" && f(x)).map((x) => `${x.id} ${x.n || ""}`.trim()).join("、");
  const old = names((x) => x.rvm), none = names((x) => x.rv == null), m = `尚無 ${revMonth % 100} 月營收，`;
  return (old && `${old} ${m}先顯示 ${rv.prior_month % 100} 月。`) + (none && `${none} ${m}營收年減時不會提醒。`);
}

// 三大法人近 5 天裡有沒收齊的日子（那天的數字是空的）：一句話；都收齊了回傳空字串
export function flowGapText(dates, v) {
  if (!dates || !v) return "";
  const days = dates.slice(-5).filter((d, i) => v.slice(-5)[i] == null);
  return days.length ? `${days.map(md).join("、")} 三大法人資料不完整，當天留空；近 5 日和連買天數只算資料完整的日子。` : "";
}
