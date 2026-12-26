// 資產頁的算法（使用者 12/26：資產配置跟風控連在一起，要有各家銀行的現金和信貸負債）。純函式，不碰畫面、不連網站。
// 只講事實：你登記了什麼、超過你自己設的線沒有、規則現在是什麼狀態；不說該買賣什麼。
import { leverageOf, moneyIn } from "./holdings.js";
import { marketOf } from "./market.js";
import { shortDay } from "./dates.js";

const N = (x, d = 0) => Number(x).toLocaleString("zh-TW", { minimumFractionDigits: 0, maximumFractionDigits: d });
export const DROPS = [0.1, 0.2, 0.3, 0.5];
const OLD_DAYS = 31;

// 5,870,000 → 587 萬；12 億 3,400 萬。填金額時寫在旁邊，少打一個 0 看得出來
export function wan(x) {
  if (x == null || Number.isNaN(x)) return "";
  const v = Math.abs(x), s = x < 0 ? "−" : "";
  if (v < 1e4) return `${s}${N(v)}`;
  if (Math.round(v / 1e4) < 1e4) return `${s}${N(v / 1e4, v < 1e6 ? 1 : 0)} 萬`;
  const yi = Math.floor(Math.round(v / 1e4) / 1e4), rest = Math.round(v / 1e4) % 1e4;
  return `${s}${N(yi)} 億${rest ? ` ${N(rest)} 萬` : ""}`;
}

// 全部加在一起（台幣）。d＝/api/money 那一份；讀不到匯率時，有美元的先不算，lost 會說
export function wealth(holdings, d) {
  const rate = d?.fx?.rate > 0 ? d.fx.rate : null;
  const lost = [], split = [];
  let tw = 0, us = 0, needFx = false;
  const items = []; // 每一檔：台幣市值、幾倍
  for (const h of holdings || []) {
    const isUs = marketOf(h) === "us";
    if (h.split) split.push(h.stock_id);
    if (h.close == null) { lost.push(h.stock_id); continue; }
    if (isUs && !rate) { needFx = true; continue; }
    const value = Number(h.close) * Number(h.shares || 0) * (isUs ? rate : 1);
    if (isUs) us += value; else tw += value;
    items.push({ id: h.stock_id, value, lev: isUs ? d?.lev?.[h.stock_id] ?? 1 : leverageOf(h.stock_id) });
  }
  let cash = 0;
  for (const c of d?.cash || []) {
    if (c.ccy === "USD" && !rate) { if (c.amount) needFx = true; continue; }
    cash += c.amount * (c.ccy === "USD" ? rate : 1);
  }
  const loans = d?.loans || [];
  const debt = loans.reduce((s, x) => s + x.left, 0), assets = tw + us + cash, net = assets - debt;
  const owed = loans.filter((x) => x.left > 0);
  const monthly = owed.reduce((s, x) => s + (x.monthly || 0), 0), noMonthly = owed.filter((x) => !(x.monthly > 0)).map((x) => x.bank);
  const interest = owed.reduce((s, x) => s + (x.left * (x.rate || 0)) / 100, 0), noRate = owed.filter((x) => x.rate == null).map((x) => x.bank);
  const exposure = items.reduce((s, x) => s + x.value * x.lev, 0);
  return { tw, us, cash, assets, debt, net, items, exposure, rate, fxDate: d?.fx?.date || null, needFx, lost: [...new Set(lost)], split: [...new Set(split)],
    cashKnown: d?.cash != null, loansKnown: d?.loans != null, owes: owed.length > 0, monthly, noMonthly, interest, noRate,
    ratio: net > 0 ? exposure / net : null, cashShare: assets > 0 ? cash / assets : null,
    months: owed.length && monthly > 0 && !noMonthly.length ? cash / monthly : null };
}

// 台股、美股、現金各占總資產多少；百分比加起來一定是 100
export function parts(w) {
  const rows = [["tw", "台股", w.tw], ["us", "美股", w.us], ["cash", "現金", w.cash]].map(([key, name, value]) => ({ key, name, value }));
  if (!(w.assets > 0)) return [];
  const raw = rows.map((r) => (r.value / w.assets) * 100), out = raw.map(Math.floor);
  const order = raw.map((x, i) => [x - out[i], i]).sort((a, b) => b[0] - a[0]);
  for (let k = 0, left = 100 - out.reduce((a, b) => a + b, 0); k < left; k += 1) out[order[k % 3][1]] += 1;
  return rows.map((r, i) => ({ ...r, pct: out[i], width: raw[i] })).filter((r) => r.value > 0);
}

// 大盤跌 x：每一檔照倍數直接乘（反向的會賺），賠到 0 為止。信貸不會跟著變少，所以看淨資產剩多少
export function crash(w, x) {
  const loss = w.items.reduce((s, h) => s + Math.min(h.value, h.value * h.lev * x), 0);
  return { x, loss, left: w.net - loss, share: w.net > 0 ? loss / w.net : null };
}

// 曝險上限白話：大盤跌三成時最多賠掉淨資產的幾 %
export const lineMeans = (max) => (max > 0 ? `設 ${N(max, 1)}%，等於大盤跌 30% 時最多大約賠掉淨資產的 ${N(max * 0.3, 1)}%` : "");

const over = (now, max) => now - max > 0.05, under = (now, min) => min - now > 0.05;
// 三條風險線。state：over 超過、ok 在線內、unset 沒設、wait 還不能比（text 說缺什麼）、na 用不到
export function lines(w, set) {
  const s = set || {}, wait = w.needFx ? "讀不到美元匯率，先不比" : !w.cashKnown ? "先填現金才能比" : "";
  const debtWait = wait || (!w.loansKnown ? "先填信貸才能比（沒有就按「沒有」）" : "");
  const ratio = w.ratio == null ? null : w.ratio * 100, share = w.cashShare == null ? null : w.cashShare * 100;
  const out = [];
  const add = (key, name, limit, now, waitText, bad, text, nowText) => {
    const state = limit == null ? "unset" : waitText ? "wait" : bad ? "over" : "ok";
    out.push({ key, name, limit: limit ?? null, state, now, nowText: waitText || nowText, text: state === "over" ? text : state === "wait" ? waitText : "" });
  };
  const broke = w.net <= 0 && w.exposure > 0;
  const nothing = w.assets > 0 ? "" : "還沒有資產可以比";
  add("exposure_max", "實際曝險上限", s.exposure_max, ratio, debtWait || nothing, broke || (ratio != null && over(ratio, s.exposure_max)),
    broke ? `負債比資產多，曝險算不出是淨資產的幾 %，一定超過你設的 ${N(s.exposure_max, 1)}%` : `實際曝險是淨資產的 ${N(ratio, 1)}%，超過你設的上限 ${N(s.exposure_max, 1)}%`,
    broke ? "負債比資產多" : ratio == null ? "—" : `${N(ratio, 1)}%`);
  add("cash_min", "現金最少占總資產", s.cash_min, share, wait || nothing, share != null && under(share, s.cash_min),
    `現金占總資產 ${N(share, 1)}%，低於你設的 ${N(s.cash_min, 1)}%`, share == null ? "—" : `${N(share, 1)}%`);
  const m = w.months, monthsWait = debtWait || (w.noMonthly.length ? `${w.noMonthly.join("、")} 沒填每月還多少，先不比` : "");
  if (w.loansKnown && !w.owes) out.push({ key: "months_min", name: "現金最少夠付信貸", limit: s.months_min ?? null, state: "na", now: null, nowText: "沒有信貸", text: "" });
  else add("months_min", "現金最少夠付信貸", s.months_min, m, monthsWait, m != null && under(m, s.months_min),
    `現金夠付 ${N(m, 1)} 個月的信貸，低於你設的 ${N(s.months_min, 1)} 個月`, m == null ? "—" : `${N(m, 1)} 個月`);
  return out;
}

// 登記的 0050、00631L 和 ETF 換檔規則現在的狀態一不一樣。target＝規則現在拿哪一檔。
// 規則沒有說要放多少錢，所以積極時只看有沒有 00631L，不比占幾成
export function ruleMatch(holdings, target, date = null) {
  const sum = (id) => (holdings || []).filter((h) => h.stock_id === id).reduce((a, h) => a + (Number(h.shares) || 0) * (h.close == null ? 0 : Number(h.close)), 0);
  const has = (id) => (holdings || []).some((h) => h.stock_id === id && h.shares > 0);
  if (target !== "0050" && target !== "00631L") return { state: "wait", text: "讀不到規則現在的狀態。" };
  const word = target === "0050" ? "保守" : "積極", head = `規則${date ? `（${shortDay(date)} 收盤）` : ""}是${word}狀態，做法是拿 ${target}`;
  if (!has("0050") && !has("00631L")) return { state: "na", text: `${head}；你沒有登記 0050 或 00631L。` };
  if (target === "0050") {
    if (!has("00631L")) return { state: "ok", text: `${head}；你登記的也沒有 00631L。` };
    const v = sum("00631L");
    return { state: "off", short: "規則現在拿 0050，你登記的還有 00631L", text: `${head}；你登記的還有 00631L${v ? `，市值 ${moneyIn(v)}` : ""}。` };
  }
  return has("00631L") ? { state: "ok", text: `${head}；你登記的有 00631L。` } : { state: "off", short: "規則現在拿 00631L，你登記的只有 0050", text: `${head}；你登記的只有 0050，沒有 00631L。` };
}

// 要提醒的事：超過你自己設的線、和規則不一樣。資產頁最上面、今天頁、紅點都用這一份
export function warnings({ holdings, data, target = null, date = null }) {
  const out = [];
  if (data) for (const l of lines(wealth(holdings, data), data.lines)) if (l.state === "over") out.push({ key: `line-${l.key}`, to: "/money", text: l.text });
  const r = ruleMatch(holdings, target, date);
  if (r.state === "off") out.push({ key: "rule-off", to: "/money", text: `跟 ETF 換檔規則不一致：${r.short}` });
  return out;
}

// 哪幾檔、哪些錢沒算進去
export function missingText(w) {
  const out = [];
  if (w.needFx) out.push("讀不到美元匯率，美股和美元現金先沒算");
  if (w.lost.length) out.push(`${w.lost.join("、")} 還沒有收盤價，沒算進去`);
  if (w.split.length) out.push(`${w.split.join("、")} 的分割或減資還沒登記，數字不準`);
  return out.join("；");
}

// 還到哪個月：2029/5、2029-05、202905、118/5（民國）都認得。空白 null、看不懂 ""
export function parseMonth(text) {
  const s = String(text ?? "").normalize("NFKC").trim().replace(/[年月.\-\s/]+/g, "/").replace(/^\/|\/$/g, "");
  if (!s) return null;
  const m = /^(\d{2,4})\/(\d{1,2})$/.exec(s) || /^(\d{4}|1\d{2})(\d{2})$/.exec(s);
  if (!m) return "";
  let y = Number(m[1]);
  if (m[1].length === 3) y += 1911; else if (m[1].length === 2) y += 2000;
  const mo = Number(m[2]);
  return mo < 1 || mo > 12 || y < 2000 || y > 2100 ? "" : `${y}-${String(mo).padStart(2, "0")}`;
}
export const monthText = (s) => (s ? `${s.slice(0, 4)}/${Number(s.slice(5, 7))}` : "");

// 銀行那格：只要名字。看起來像帳號的不收
export function bankProblem(s) {
  const t = String(s || "").trim();
  if (!t) return "要填";
  if ((t.normalize("NFKC").match(/\d/g) || []).length >= 6) return "不要填帳號，寫銀行名字就好";
  return t.length > 20 ? "太長了，20 個字以內" : "";
}

// 填了超過一個月：信貸會越還越少，提醒重看一次
export function oldText(x, today, loan = false) {
  const days = (Date.parse(today) - Date.parse(x.on)) / 864e5;
  if (!(days > OLD_DAYS)) return "";
  return loan ? `${shortDay(x.on)} 填的，之後還掉的還沒扣` : `${shortDay(x.on)} 填的`;
}
