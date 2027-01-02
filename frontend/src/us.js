// 美股頁面用到的字和小算法（不碰畫面、不連網站，用 node --test 測）
import { N, S, md } from "./components/market/fmt.js";

export function usStaleText(date, fresh) {
  if (!fresh || !date) return "";
  if (fresh.stale) return `美股資料更新至 ${md(date)}，${md(fresh.expected)} 尚未更新。`;
  return fresh.failed_at ? `美股資料更新失敗，目前顯示 ${md(date)} 收盤資料。` : "";
}

// 市場頁最上面那句：指數漲跌＋有多少成分股在 50 日線上。只說現在的樣子，不叫人買賣
export function usHeadline(ret, above50) {
  if (ret == null || above50 == null) return "美股市場";
  const up = ret >= 0, flat = Math.abs(ret) < 0.05, few = above50 < 50;
  const move = flat ? "標普 500 持平" : `標普 500 ${up ? "漲" : "跌"} ${N(Math.abs(ret), 1)}%`;
  const turn = !flat && up === few ? "但" : ""; // 漲了但多數還弱、跌了但多數還強
  return `${move}，${turn}${few ? "只有 " : turn ? " " : ""}${N(above50, 0)}% 的成分股站上 50 日線`;
}

// 10 年減 2 年公債殖利率（百分點）；其中一個沒有就空著
export const spread = (a, b) => (a || []).map((v, i) => (v == null || b?.[i] == null ? null : Math.round((v - b[i]) * 100) / 100));
// 和 k 個交易日前比；中間有缺就往前找那一天，那天沒有就是空的
export function change(v, k = 1) {
  const i = (v || []).findLastIndex((x) => x != null);
  return i - k >= 0 && v[i - k] != null ? v[i] - v[i - k] : null;
}

export const VIX_WORD = (v) => (v == null ? "" : v < 15 ? "平穩" : v < 20 ? "正常" : v < 30 ? "偏高" : "恐慌");
export const curveWord = (x) => (x == null ? "" : x < 0 ? "殖利率倒掛，短天期利率高於長天期" : "正常，長天期利率高於短天期");

// ADR 換算台幣比台股貴或便宜多少
export function adrText(a) {
  if (!a) return "";
  const head = `1 單位 ADR 等於 ${a.ratio} 股普通股`;
  if (a.twd == null) return `${head}；沒有匯率資料，不能換算`;
  if (a.premium == null) return `${head}，折合每股約 NT$${N(a.twd, 1)}；沒有台股收盤價可以比較`;
  return `${head}，折合每股約 NT$${N(a.twd, 1)}，較台股 ${a.tw_id} ${md(a.tw_date)} 收盤價 NT$${N(a.tw_close, a.tw_close < 100 ? 2 : 0)} ${a.premium >= 0 ? "溢價" : "折價"} ${N(Math.abs(a.premium), 1)}%`;
}

export const leverText = (lev) => (!lev || lev === 1 ? "" : lev < 0
  ? `反向 ${N(-lev, 0)} 倍 ETF：追蹤指數單日漲跌的反向 ${N(-lev, 0)} 倍，長期持有淨值會耗損，不適合長期持有。`
  : `${N(lev, 0)} 倍槓桿 ETF：追蹤指數單日漲跌的 ${N(lev, 0)} 倍，盤整時淨值會耗損，長期報酬率不會是指數的 ${N(lev, 0)} 倍。`);

// 只說比線高還是低，不說趨勢好壞（12/27 第一次看的人：寫趨勢向上，圖上的線卻往下）
export const lineGap = (n, d) => `${d >= 0 ? "站上" : "跌破"} ${n} 日線（乖離率 ${S(d, 1)}%）`;
// 股價還在 200 日線上、卻跌破 50 日線時，才多說一句
export const lineBits = (d50, d200) => (d200 >= 0 && d50 < 0 ? [lineGap(50, d50)] : []);

// 個股頁的一句話：比 200 日線高或低多少＋離一年高點多遠
export function usTrend({ d50, d200, h52 }) {
  if (d200 == null) return { word: "尚無 200 日線", bits: ["上市不滿 200 個交易日"] };
  const word = lineGap(200, d200), bits = lineBits(d50 ?? 0, d200);
  if (h52 != null) bits.push(h52 > -3 ? "接近 52 週高點" : `距 52 週高點 ${N(h52, 1)}%`);
  return { word, bits };
}
export const usRsText = (v, adr = false) => (v == null ? (adr ? "只算標普 500、那斯達克 100 個股，不含台股 ADR" : "上市不到半年，無法計算")
  : `近半年漲幅排名贏過 ${N(v, 0)}% 的大型股`);
export function usBetaText(beta, corr) {
  if (beta == null) return "資料不足";
  if (corr != null && Math.abs(corr) < 0.3) return `和標普 500 相關性低`;
  return `標普 500 跌 10% 時，平均約${beta >= 0 ? "跌" : "漲"} ${N(Math.abs(beta) * 10, 0)}%`;
}
export const pp = (x, d = 2) => (x == null ? "—" : `${S(x, d)} 個百分點`);
// 持股清單用的短說法：「3 倍槓桿」「反向 1 倍」；一般 ETF、個股是空的
export const leverOf = (lev) => (!lev || lev === 1 ? "" : lev < 0 ? `反向 ${N(-lev, 0)} 倍` : `${N(lev, 0)} 倍槓桿`);

// 整個市場的成交值只有平常的一半不到：多半是提早收盤（耶誕節前一天、感恩節隔天），量比、爆量會偏低
export const quietText = (x, date) => (x == null || x >= 0.5 ? "" : `${md(date)} 整體成交金額只有前 20 日平均的 ${N(x, 1)} 倍，可能是提早收盤，量比會偏低。`);
// 收盤在 50、200 日線的哪一邊：只說位置
export function placeText(d50, d200) {
  const out = [[50, d50], [200, d200]].filter(([, d]) => d != null).map(([n, d]) => lineGap(n, d));
  return out.length ? `收盤${out.join("、")}` : "尚無均線資料";
}
// 標普 500 那天漲跌：指數還沒更新到那天，就用同一天的 SPY，不拿前一天的指數當今天的
export const spDay = (d) => (d?.indexes?.["^GSPC"]?.date === d?.date ? d?.indexes["^GSPC"].ret1 : d?.lines?.SPY?.ret1) ?? null;

// 季財報。季底在月初幾天的（52 週制，例如 11/1）算前一個月
export function quarterText(end) {
  if (!end) return "";
  let [y, m, d] = end.split("-").map(Number);
  if (d <= 7 && (m -= 1) === 0) { m = 12; y -= 1; }
  const s = m - 2;
  return `${s > 0 ? y : y - 1}/${s > 0 ? s : s + 12}～${m} 月`;
}
const CCY = { USD: "美元", TWD: "台幣", EUR: "歐元", GBP: "英鎊", CNY: "人民幣", JPY: "日圓", CAD: "加幣", CHF: "瑞士法郎", KRW: "韓元" };
export const ccyText = (c) => CCY[c] || c;
export const inYi = (v) => (v == null ? "—" : N(v / 1e8, Math.abs(v) >= 1e10 ? 0 : 1)); // 元 → 億元
// 最近一季兩句話：營收和去年同季比、每股盈餘和去年同季比。沒有的就說沒有，不猜
export function finText(fin) {
  const q = fin?.q?.at(-1);
  if (!q) return [];
  const rev = q.rev == null ? "營收：Yahoo 沒有這一季的資料"
    : `營收 ${inYi(q.rev)} 億${ccyText(fin.ccy)}${fin.yoy == null ? "，沒有去年同季資料" : Math.abs(fin.yoy) < 0.05 ? "，和去年同季差不多" : `，${fin.yoy > 0 ? "年增" : "年減"} ${N(Math.abs(fin.yoy), 1)}%`}`;
  if (fin.ccy !== "USD") return [rev];
  const usd = (v) => `${v < 0 ? "−" : ""}${N(Math.abs(v), 2)} 美元`;
  const eps = q.eps == null ? "每股盈餘：沒有這一季的資料"
    : `每股${q.eps < 0 ? "虧損" : "盈餘"} ${N(Math.abs(q.eps), 2)} 美元${fin.eps_ly == null ? "" : `，去年同季 ${usd(fin.eps_ly)}`}`;
  return [rev, eps];
}

// 這段期間從高點跌最少的那一種，只比買了一直抱著的（照規則那個有時候放現金，不一起比）。不到三個月、或有兩個一樣，就不標
export function calmest(accounts, last) {
  const on = accounts.filter((a) => a.mdd != null && a.id !== "rule"), first = on[0]?.started_on;
  if (on.length < 2 || !first || (Date.parse(last) - Date.parse(first)) / 864e5 < 90) return "";
  const [a, b] = [...on].sort((p, q) => q.mdd - p.mdd);
  return a.mdd - b.mdd > 1e-9 ? a.id : "";
}

// 表的順序：跌得少的在上面；QQQ 照規則那個不是一直抱著，放最後
export const byDrop = (accounts) => [...accounts].sort((a, b) => (a.id === "rule") - (b.id === "rule") || (b.mdd ?? -1) - (a.mdd ?? -1));

// 本益比。算不準的寫原因，不給數字
const PE_WHY = { 沒財報: "沒有財報資料", 外幣: "財報不是用美元計價", 太舊: "最近一季財報太舊", 缺季: "近四季每股盈餘資料不全", 剛分割: "最近股票分割，每股盈餘可能還沒調整", 沒收盤: "沒有收盤價" };
const PE_SHORT = { 沒財報: "—", 太舊: "財報太舊", 缺季: "資料不全", 剛分割: "剛分割", 沒收盤: "沒有收盤價" }; // 選股表那一格；左邊是後端給的代碼，不能改
export function peText(p) {
  if (!p) return [];
  if (p.why === "虧損") return [`本益比：近四季合計每股虧損 ${N(Math.abs(p.eps4), 2)} 美元，不適用`];
  if (p.pe == null) return [`本益比：${PE_WHY[p.why] || "資料不足"}，不計算`];
  const s = p.sector, odd = p.why === "*" ? ["近四季有單季獲利異常，可能含一次性損益，本益比可能不準。"] : [], out = [`本益比 ${N(p.pe, 1)} 倍（近四季每股盈餘合計 ${N(p.eps4, 2)} 美元）`];
  if (s?.median != null) {
    const x = (p.pe / s.median - 1) * 100;
    out.push(`同類股中位數 ${N(s.median, 1)} 倍，${Math.abs(x) < 5 ? "和同類股差不多" : `比同類股${x > 0 ? "高" : "低"} ${N(Math.abs(x), 0)}%`}`);
  }
  return [...out, ...odd];
}
// 選股表那一格：有數字寫數字，沒有就寫為什麼
export const peCell = (v, r) => (v != null ? N(v, 1) + (r.pw || "") : PE_SHORT[r.pw] || r.pw || "—");

// 下次財報日：多數是 Yahoo 照往年估的
export function nextText(x) {
  if (!x?.day) return "";
  return x.est ? `下次財報約 ${md(x.day)}（Yahoo 預估，可能變動）` : `下次財報 ${md(x.day)}（Yahoo 標示已確認，仍可能變動）`;
}
// 放空餘額底下那行小字
export function shortText(x) {
  if (!x) return "";
  const parts = [x.pct == null ? `${N(x.n / 1e4, 0)} 萬股` : "占流通股", `${md(x.date)} 結算`];
  if (x.chg != null) parts.push(Math.abs(x.chg) < 0.5 ? "和上次差不多" : `比上次${x.chg > 0 ? "增加" : "減少"} ${N(Math.abs(x.chg), 0)}%`);
  if (x.days > 0) parts.push(`回補天數 ${N(x.days, 1)} 天`);
  return parts.join("・");
}
