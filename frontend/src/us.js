// 美股頁面用到的字和小算法（不碰畫面、不連網站，用 node --test 測）
import { N, S, md } from "./components/market/fmt.js";

export function usStaleText(date, fresh) {
  if (!fresh || !date) return "";
  if (fresh.stale) return `美股資料停在 ${md(date)}，應該已有 ${md(fresh.expected)} 的收盤，還沒更新到。`;
  return fresh.failed_at ? `美股最近一次更新沒成功，現在看到的是 ${md(date)} 的收盤。` : "";
}

// 市場頁最上面那句：指數漲跌＋有多少成分股在 50 日線上。只說現在的樣子，不叫人買賣
export function usHeadline(ret, above50) {
  if (ret == null || above50 == null) return "美股市場";
  const up = ret >= 0, flat = Math.abs(ret) < 0.05, few = above50 < 50;
  const move = flat ? "標普 500 幾乎沒動" : `標普 500 ${up ? "漲" : "跌"} ${N(Math.abs(ret), 1)}%`;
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

export const VIX_WORD = (v) => (v == null ? "" : v < 15 ? "很平靜" : v < 20 ? "平常" : v < 30 ? "緊張" : "恐慌");
export const curveWord = (x) => (x == null ? "" : x < 0 ? "倒掛：短天期利率比長天期高" : "正常：長天期利率比短天期高");

// ADR 換算台幣比台股貴或便宜多少
export function adrText(a) {
  if (!a) return "";
  const head = `1 單位 ADR 等於 ${a.ratio} 股台股`;
  if (a.twd == null) return `${head}；這次沒有匯率，先不換算`;
  if (a.premium == null) return `${head}，換算一股約 NT$${N(a.twd, 1)}；沒有台股收盤可以比`;
  return `${head}，換算一股約 NT$${N(a.twd, 1)}，比台股 ${a.tw_id} 的 ${md(a.tw_date)} 收盤 NT$${N(a.tw_close, a.tw_close < 100 ? 2 : 0)} ${a.premium >= 0 ? "貴" : "便宜"} ${N(Math.abs(a.premium), 1)}%`;
}

export const leverText = (lev) => (!lev || lev === 1 ? "" : lev < 0
  ? `這是反向 ${N(-lev, 0)} 倍 ETF：每天重設成指數漲跌的反方向 ${N(-lev, 0)} 倍，指數跌它漲；放久了會慢慢耗損，不適合長期拿著。`
  : `這是 ${N(lev, 0)} 倍槓桿 ETF：每天重設成指數漲跌的 ${N(lev, 0)} 倍，盤整來回時會慢慢耗損，長期拿著的報酬不等於指數的 ${N(lev, 0)} 倍。`);

// 只說在線的哪一邊，不說趨勢好壞（12/27 第一次看的人：寫趨勢向上，圖上的線卻往下）
export const lineWord = (d50, d200) => (d200 < 0 ? "在 200 日線下" : d50 == null || d50 >= 0 ? "在 200 日線上" : "在 200 日線上、50 日線下");

// 個股頁的一句話：在線的哪一邊＋離 200 日線、一年高點多遠
export function usTrend({ d50, d200, h52 }) {
  if (d200 == null) return { word: "還算不出趨勢", bits: ["上市不滿 200 個交易日"] };
  const word = lineWord(d50, d200);
  const bits = [`離 200 日線 ${S(d200, 1)}%`];
  if (h52 != null) bits.push(h52 > -3 ? "接近一年高點" : `離一年高點 ${N(h52, 1)}%`);
  return { word, bits };
}
export const usRsText = (v, adr = false) => (v == null ? (adr ? "只排標普 500、那斯達克 100 的個股，台灣 ADR 不排" : "上市不到半年，還不能排") : v >= 90 ? "近半年贏過九成的大型股" : v >= 70 ? "比七成的大型股強"
  : v >= 30 ? "跟大部分大型股差不多" : v >= 10 ? "比七成的大型股弱" : "比九成的大型股弱");
export function usBetaText(beta, corr) {
  if (beta == null) return "資料不夠";
  if (corr != null && Math.abs(corr) < 0.3) return `和標普 500 關係弱（相關係數 ${N(corr, 2)}），漲跌主要看自己`;
  return `標普 500 跌 10%，這檔平均約${beta >= 0 ? "跌" : "漲"} ${N(Math.abs(beta) * 10, 0)}%`;
}
export const pp = (x, d = 2) => (x == null ? "—" : `${S(x, d)} 個百分點`);
// 持股清單用的短說法：「3 倍槓桿」「反向 1 倍」；一般 ETF、個股是空的
export const leverOf = (lev) => (!lev || lev === 1 ? "" : lev < 0 ? `反向 ${N(-lev, 0)} 倍` : `${N(lev, 0)} 倍槓桿`);

// 整個市場的成交值只有平常的一半不到：多半是提早收盤（耶誕節前一天、感恩節隔天），量比、爆量會偏低
export const quietText = (x, date) => (x == null || x >= 0.5 ? "" : `${md(date)} 整體成交值只有平常的 ${N(x, 1)} 倍，多半是提早收盤，量比會偏低。`);
// 收盤在 50、200 日線的哪一邊：只說位置
export function placeText(d50, d200) {
  const one = (n, d) => (d == null ? null : `${n} 日線${d >= 0 ? "上" : "下"} ${N(Math.abs(d), 1)}%`);
  const out = [one(50, d50), one(200, d200)].filter(Boolean);
  return out.length ? `收盤在 ${out.join("、")}` : "還沒有均線資料";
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
  const rev = q.rev == null ? "營收：Yahoo 沒有這一季的數字"
    : `營收 ${inYi(q.rev)} 億${ccyText(fin.ccy)}${fin.yoy == null ? "，沒有去年同季可以比" : Math.abs(fin.yoy) < 0.05 ? "，和去年同季差不多" : `，比去年同季${fin.yoy > 0 ? "多" : "少"} ${N(Math.abs(fin.yoy), 1)}%`}`;
  if (fin.ccy !== "USD") return [rev];
  const usd = (v) => `${v < 0 ? "−" : ""}${N(Math.abs(v), 2)} 美元`;
  const eps = q.eps == null ? "每股盈餘：這一季沒有可用的數字"
    : `每股${q.eps < 0 ? "虧損" : "盈餘"} ${N(Math.abs(q.eps), 2)} 美元${fin.eps_ly == null ? "" : `，去年同季 ${usd(fin.eps_ly)}`}`;
  return [rev, eps];
}

// 美股模擬帳戶：比例用「成」說（70 → 七成）；每種配法固定一個顏色，表和圖同一個
const TEN = "零一二三四五六七八九十";
export const tenths = (w) => (w % 10 ? `${w}%` : `${TEN[w / 10]}成`);
export const mixText = (w) => Object.entries(w || {}).filter(([, x]) => x).map(([s, x]) => `${s} ${tenths(x)}`).join("、");
// 自己填的那格：加起來要剛好 10 成
export function mixLeft(w) {
  const left = 10 - Object.values(w).reduce((a, b) => a + (b || 0), 0);
  return left === 0 ? "" : left > 0 ? `還差 ${left} 成` : `多了 ${-left} 成`;
}
// 開始日期的快速選項：[名稱, 日期]。資料到哪天就從那天往回算
export function starts(last, earliest) {
  const y = Number(last.slice(0, 4)), five = `${y - 5}${last.slice(4).replace("-02-29", "-02-28")}`;
  return [["今年", `${y}-01-02`], ["近 5 年", five], [`${earliest.slice(0, 4)} 年起`, earliest]].filter(([, d], i) => d >= earliest && d <= last && (i === 2 || d !== earliest));
}

// 本益比。算不準的寫原因，不給數字
const PE_WHY = { 沒財報: "沒有財報資料", 外幣: "這家不用美元記帳，每股盈餘換算不確定", 太舊: "最近一季的財報太舊", 缺季: "近四季的每股盈餘不齊", 剛分割: "最近做過股票分割，每股盈餘可能還沒跟著改", 沒收盤: "沒有收盤價" };
export function peText(p) {
  if (!p) return [];
  if (p.why === "虧損") return [`本益比：近四季合計每股虧損 ${N(Math.abs(p.eps4), 2)} 美元，算不出來`];
  if (p.pe == null) return [`本益比：${PE_WHY[p.why] || "資料不夠"}，先不算`];
  const s = p.sector, odd = p.why === "*" ? ["近四季裡有一季特別高或特別低，可能是一次性的賺賠，本益比會失真。"] : [], out = [`本益比 ${N(p.pe, 1)} 倍（近四季每股盈餘合計 ${N(p.eps4, 2)} 美元）`];
  if (s?.median != null) {
    const x = (p.pe / s.median - 1) * 100;
    out.push(`同類股中位數 ${N(s.median, 1)} 倍，這檔${Math.abs(x) < 5 ? "差不多" : `${x > 0 ? "高" : "低"} ${N(Math.abs(x), 0)}%`}`);
  }
  return [...out, ...odd];
}
// 選股表那一格：有數字寫數字，沒有就寫為什麼
export const peCell = (v, r) => (v != null ? N(v, 1) + (r.pw || "") : r.pw || "—");

// 下次財報日：多數是 Yahoo 照往年估的
export function nextText(x) {
  if (!x?.day) return "";
  return x.est ? `下次財報大約 ${md(x.day)}（Yahoo 估的，可能會變）` : `下次財報 ${md(x.day)}（Yahoo 標示已確認，還是可能改）`;
}
// 放空餘額底下那行小字
export function shortText(x) {
  if (!x) return "";
  const parts = [x.pct == null ? `${N(x.n / 1e4, 0)} 萬股` : "占流通股", `${md(x.date)} 結算`];
  if (x.chg != null) parts.push(Math.abs(x.chg) < 0.5 ? "和上次差不多" : `比上次${x.chg > 0 ? "多" : "少"} ${N(Math.abs(x.chg), 0)}%`);
  if (x.days > 0) parts.push(`照平常的量要 ${N(x.days, 1)} 天才買得回來`);
  return parts.join("・");
}
