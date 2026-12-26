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
  let cash = 0, cashFx = false; // cashFx：有美元現金、但讀不到匯率
  for (const c of d?.cash || []) {
    if (c.ccy === "USD" && !rate) { if (c.amount) needFx = cashFx = true; continue; }
    cash += c.amount * (c.ccy === "USD" ? rate : 1);
  }
  const loans = d?.loans || [];
  const debt = loans.reduce((s, x) => s + x.left, 0), assets = tw + us + cash, net = assets - debt;
  const owed = loans.filter((x) => x.left > 0);
  const monthly = owed.reduce((s, x) => s + (x.monthly || 0), 0), noMonthly = owed.filter((x) => !(x.monthly > 0)).map((x) => x.bank);
  const interest = owed.reduce((s, x) => s + (x.left * (x.rate || 0)) / 100, 0), noRate = owed.filter((x) => x.rate == null).map((x) => x.bank);
  const exposure = items.reduce((s, x) => s + x.value * x.lev, 0);
  return { tw, us, cash, assets, debt, net, items, exposure, rate, fxDate: d?.fx?.date || null, needFx, cashFx, lost: [...new Set(lost)], split: [...new Set(split)],
    cashKnown: d?.cash != null, loansKnown: d?.loans != null, filled: d?.cash != null && d?.loans != null, owes: owed.length > 0, monthly, noMonthly, interest, noRate,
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

// 曝險上限白話：大盤跌三成時大約賠掉淨資產的幾 %
export const lineMeans = (max) => (max > 0 ? `設 ${N(max, 1)}%：大盤跌 30%，淨資產大約少 ${N(max * 0.3, 1)}%` : "");
// 大到沒有意義的百分比（淨資產快歸零）不寫一長串
export const pctText = (x, d = 1) => (x == null ? "—" : x > 9.99 ? "超過 999%" : `${N(x * 100, d)}%`);

const over = (now, max) => now - max > 0.05, under = (now, min) => min - now > 0.05;
// 三條風險線。state：over 超過、ok 在線內、unset 沒設、wait 還不能比（text 說缺什麼）、na 用不到
export function lines(w, set) {
  // 有股票沒算進去時不能說「在線內」：少算一檔正二，曝險會低很多
  const s = set || {}, wait = !w.cashKnown ? "先填現金才能比" : w.needFx ? "讀不到美元匯率，先不比"
    : w.lost.length ? `${w.lost.join("、")} 還沒有收盤價，先不比` : w.split.length ? `${w.split.join("、")} 的分割還沒登記，先不比` : "";
  const debtWait = wait || (!w.loansKnown ? "先填信貸才能比（沒有就按「沒有」）" : "");
  const ratio = w.ratio == null ? null : w.ratio * 100, share = w.cashShare == null ? null : w.cashShare * 100;
  const out = [];
  const add = (key, name, limit, now, waitText, bad, text, nowText) => {
    const state = limit == null ? "unset" : waitText ? "wait" : bad ? "over" : "ok";
    out.push({ key, name, limit: limit ?? null, state, wait: !!waitText, now, nowText: waitText || nowText, text: state === "over" ? text : state === "wait" ? `「${name}」這次沒比：${waitText}` : "" });
  };
  const broke = w.net <= 0 && w.exposure > 0;
  const nothing = w.assets > 0 ? "" : "還沒有資產可以比";
  add("exposure_max", "實際曝險上限", s.exposure_max, ratio, debtWait || nothing, broke || (ratio != null && over(ratio, s.exposure_max)),
    broke ? `淨資產是${w.net < 0 ? "負的" : " 0"}，還有 ${moneyIn(w.exposure)} 跟著大盤漲跌，超過你設的曝險上限 ${N(s.exposure_max, 1)}%` : `實際曝險是淨資產的 ${pctText(w.ratio)}，超過你設的上限 ${N(s.exposure_max, 1)}%`,
    broke ? `淨資產是${w.net < 0 ? "負的" : " 0"}` : pctText(w.ratio));
  add("cash_min", "現金最少占總資產", s.cash_min, share, wait || nothing, share != null && under(share, s.cash_min),
    `現金占總資產 ${N(share, 1)}%，低於你設的 ${N(s.cash_min, 1)}%`, share == null ? "—" : `${N(share, 1)}%`);
  // 這條只跟現金和信貸有關：股票缺價、沒登記分割都照樣比
  const moneyWait = !w.cashKnown ? "先填現金才能比" : w.cashFx ? "讀不到美元匯率，先不比" : !w.loansKnown ? "先填信貸才能比（沒有就按「沒有」）" : "";
  const m = w.months, monthsWait = moneyWait || (w.noMonthly.length ? `${w.noMonthly.join("、")} 沒填每月還多少，先不比` : "");
  if (w.loansKnown && !w.owes) out.push({ key: "months_min", name: "現金最少夠付信貸", limit: s.months_min ?? null, state: "na", now: null, nowText: "沒有信貸", text: "" });
  else {
    const clear = w.cash >= w.debt; // 現金夠一次還清：不用再比幾個月（快還完時才不會誤報）
    add("months_min", "現金最少夠付信貸", s.months_min, m, moneyWait || (clear ? "" : monthsWait), !clear && m != null && under(m, s.months_min),
      `現金夠付 ${N(m, 1)} 個月的信貸，低於你設的 ${N(s.months_min, 1)} 個月`, clear ? "夠全部還清" : m == null ? "—" : `${N(m, 1)} 個月`);
  }
  return out;
}

// 大盤漲跌 x 之後的樣子：每一檔照倍數乘（跟大跌試算同一個算法），現金和信貸不變
function moved(w, x) {
  let exposure = 0, stock = 0;
  for (const h of w.items) { const v = h.value * Math.max(0, 1 + h.lev * x); stock += v; exposure += v * h.lev; }
  const assets = stock + w.cash, net = assets - w.debt;
  return { ratio: net > 0 ? exposure / net : exposure > 0 ? Infinity : 0, cashShare: assets > 0 ? w.cash / assets : 1 };
}
// 離線還有多遠：在線內＝大盤大約再跌或再漲幾 % 會碰到；超過了＝差多少錢。只算，不說該怎麼做
const FAR = 50;
export function roomText(w, l) {
  if (l.limit == null) return "";
  if (l.state === "over") {
    const gap = l.key === "exposure_max" ? (w.net > 0 ? w.exposure - (l.limit / 100) * w.net : 0)
      : l.key === "cash_min" ? (l.limit / 100) * w.assets - w.cash : Math.min(l.limit * w.monthly, w.debt) - w.cash;
    return gap >= 1 ? `${l.key === "exposure_max" ? "比上限多" : "還差"} ${moneyIn(gap)}` : "";
  }
  if (l.state !== "ok" || l.key === "months_min" || !w.items.length) return "";
  const hit = (s) => {
    for (let k = 1; k <= FAR; k += 1) {
      const m = moved(w, (s * k) / 100);
      if (l.key === "exposure_max" ? over(m.ratio * 100, l.limit) : under(m.cashShare * 100, l.limit)) return k;
    }
    return 0;
  };
  const down = hit(-1), up = hit(1), say = l.key === "exposure_max" ? "會超過" : "會不夠";
  if (!down && !up) return `大盤漲跌 ${FAR}% 以內都還在線內`;
  return `大盤${[down && `再跌大約 ${down}%`, up && `再漲大約 ${up}%`].filter(Boolean).join("，或")}，就${say}`;
}

// 一行說完風險線現在怎樣
export function linesText(list) {
  const n = (k) => list.filter((l) => l.state === k).length, set = list.filter((l) => ["over", "ok", "wait"].includes(l.state)).length;
  if (!set) return "還沒設風險線";
  if (n("ok") === set) return `你設的 ${set} 條風險線都在線內`;
  return `你設的 ${set} 條風險線：${[["over", "條超過"], ["wait", "條沒比"], ["ok", "條在線內"]].filter(([k]) => n(k)).map(([k, t]) => `${n(k)} ${t}`).join("、")}`;
}

// 填的日子太舊、或之後又記過買賣：在線內也不能太放心
export function staleText(d, today) {
  const cash = (d?.cash || []).filter((c) => c.amount).map((c) => c.on).sort(), loans = (d?.loans || []).filter((c) => c.left).map((c) => c.on).sort();
  const old = (day) => (Date.parse(today) - Date.parse(day)) / 864e5 > OLD_DAYS, out = [];
  if (cash.length && d.last_trade && d.last_trade > cash.at(-1) && d.last_trade <= today) out.push(`${shortDay(d.last_trade)} 記過買賣，現金還是 ${shortDay(cash.at(-1))} 填的`);
  else if (cash.length && old(cash[0])) out.push(`有現金還是 ${shortDay(cash[0])} 填的`);
  if (loans.length && old(loans[0])) out.push(`有信貸還是 ${shortDay(loans[0])} 填的，之後還掉的沒扣`);
  return out.join("；");
}

// 登記的 0050、00631L 和 ETF 換檔規則現在的狀態一不一樣。target＝規則現在拿哪一檔。
// flipped：規則剛換的那天
export function ruleMatch(holdings, target, flipped = "") {
  const mine = (id) => (holdings || []).filter((h) => h.stock_id === id && h.shares > 0);
  const sum = (id) => moneyIn(mine(id).reduce((a, h) => a + Number(h.shares) * Number(h.close || 0), 0));
  if (target !== "0050" && target !== "00631L") return { state: "wait", text: "讀不到 ETF 換檔規則現在的狀態" };
  const now = `規則${flipped ? ` ${shortDay(flipped)} 剛換，` : ""}現在拿 ${target}`, base = mine("0050").length > 0, twice = mine("00631L").length > 0;
  if (!base && !twice) return { state: "na", text: `ETF 換檔${now}，你沒有登記 0050 或 00631L` };
  if (target === "0050") return twice ? { state: "off", text: `跟 ETF 換檔規則不一致：${now}，你登記的還有 00631L` }
    : { state: "ok", text: `跟 ETF 換檔規則一致：${now}，你登記的也是` };
  if (!twice) return { state: "off", text: `跟 ETF 換檔規則不一致：${now}，你登記的只有 0050` };
  // 兩檔都有：規則只說拿哪一檔、沒說放多少，不能說「一致」
  if (base) return { state: "both", text: `ETF 換檔${now}，你兩檔都有（00631L ${sum("00631L")}、0050 ${sum("0050")}）；規則沒說各放多少，這裡不比` };
  return { state: "ok", text: `跟 ETF 換檔規則一致：${now}，你登記的也是` };
}

// 要提醒的事：超過你自己設的線、和規則不一樣。資產頁最上面、今天頁、紅點都用這一份
// flip：規則就是最新這天換的
export function warnings({ holdings, data, target = null, date = null, flip = false }) {
  const out = [];
  // 設了線卻沒辦法比的也要說，不然看起來像沒事。同一個原因的寫在一起
  const list = data ? lines(wealth(holdings, data), data.lines) : [], waits = list.filter((l) => l.state === "wait" && l.limit != null);
  if (waits.length) out.push({ key: "line-wait", to: "/money", text: `${waits.length} 條風險線這次沒比：${[...new Set(waits.map((l) => l.nowText))].join("；")}` });
  for (const l of list) if (l.state === "over") out.push({ key: `line-${l.key}`, to: "/money", text: l.text });
  const r = ruleMatch(holdings, target, flip ? date : "");
  if (r.state === "off") out.push({ key: "rule-off", to: "/money", text: r.text });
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

// 照每月還款估現在大約剩多少本金（從填的那天起，滿一個月算還一次）。沒填利率、月付，或還不滿一個月就不估
export function loanGuess(c, today) {
  if (c.rate == null || !(c.monthly > 0) || !(c.left > 0)) return null;
  const [y, m, d] = c.on.split("-").map(Number), [Y, M, D] = today.split("-").map(Number);
  const n = (Y - y) * 12 + M - m - (D < d ? 1 : 0), r = c.rate / 1200;
  if (n < 1) return null;
  let left = c.left;
  for (let i = 0; i < Math.min(n, 600) && left > 0; i += 1) left = left * (1 + r) - c.monthly;
  return left < c.left ? Math.max(0, Math.round(left)) : null;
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

// 兩份內容一不一樣（欄位順序、空白和 null 不算不同）
const plain = (x) => JSON.stringify(x ?? null, (k, v) => (v && typeof v === "object" && !Array.isArray(v) ? Object.fromEntries(Object.keys(v).sort().filter((n) => v[n] != null).map((n) => [n, v[n]])) : v));
export const sameData = (a, b) => plain(a) === plain(b);

// 銀行那格：只要名字。看起來像帳號的不收
export function bankProblem(s) {
  const t = String(s || "").trim();
  if (!t) return "要填";
  if ((t.normalize("NFKC").match(/\d/g) || []).length >= 6) return "不要填帳號，寫銀行名字就好";
  return t.length > 20 ? "太長了，20 個字以內" : "";
}

// 填了超過一個月，要重看一次
export const isOld = (x, today) => (Date.parse(today) - Date.parse(x.on)) / 864e5 > OLD_DAYS;
