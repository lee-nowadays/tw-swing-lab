// 資產頁的算法（使用者 12/26：資產配置跟風控連在一起，要有各家銀行的現金和信貸負債）。純函式，不碰畫面、不連網站。
// 只講事實：你登記了什麼、超過風險線沒有、規則現在是什麼狀態；不說該買賣什麼。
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

// ── 照策略訂的風險線（使用者 12/26：「風控是你依照策略直接訂給我」）。你自己改過的優先，伺服器只存改過的 ──
// 曝險上限：一半跟 ETF 換檔規則、一半一直放 0050（網站算回測用的配法，results/allocations.json 的 half；策略裡量化不能比長期多）
//   → 保守（拿 0050）100%、積極（拿正二）150%；有信貸一律 100%。都是暫定，1 月選好比例、資料填好再改。
// 現金占比：規則不留現金，推不出來，不訂。付信貸：6 個月是一般預備金的做法，不是回測算的。
export const CAP = { "0050": 100, "00631L": 150 }, MONTHS = 6;
// 有信貸：積極時也只用 100%。回測都沒有借錢，150% 是用正二湊的（賠不到負的、轉保守會換掉）；借錢湊的跌得深很多，沒有資料撐它。
// flip：規則就是最新這天換的。隔天開盤才換檔，所以那天還用換之前的上限
export function planLines(target, flip = false, owes = false) {
  const t = flip ? { "0050": "00631L", "00631L": "0050" }[target] : target, follows = !owes;
  return { exposure_max: owes ? CAP["0050"] : CAP[t] ?? null, cash_min: null, months_min: MONTHS, owes, follows,
    noRule: follows && !CAP[t], flip: follows && flip && !!CAP[t], next: CAP[target] ?? null };
}
// 每條線：數字怎麼來的、過去資料說得出什麼。2008 年的數字：第二輪獨立檢查實際跑的（模擬正二每年扣 2.5%，2007-10-29 到 2008-11-20）
export function planWhy(key, target, plan) {
  const half = `保守 ${CAP["0050"]}%、積極 ${CAP["00631L"]}%`;
  if (key === "exposure_max") return [
    ...(plan.owes ? [`你有信貸，所以先用 ${plan.exposure_max}%，規則積極時也一樣：借來的錢不算進可以押的錢。網站的回測都沒有借錢，借錢押超過 100% 沒有資料支持。`,
      `沒有信貸的話，會是${half}，照「一半的錢跟規則、一半一直放 0050」算。規則積極時拿正二，可能就會超過 100%；要照規則還是照這條線，等你填好資料再一起決定。`]
      : [plan.noRule ? "讀不到 ETF 換檔規則現在的狀態，這條先不比。" : plan.flip ? `規則剛換，隔天開盤才換檔，所以下一個交易日上限再改成 ${plan.next}%。`
        : `規則現在${target === "0050" ? "保守、拿 0050" : "積極、拿正二"}，所以是 ${plan.exposure_max}%。`,
      `${half}，跟著規則自動換。這是照「一半的錢跟規則、一半一直放 0050」算的，1 月選好比例再改。有信貸的話，積極時也只用 ${CAP["0050"]}%。`]),
    "一半跟規則，2015 到 2026 年回測每年 24.5%、最多跌 37.8%；全部跟規則是每年 30.4%、最多跌 45.2%。不保證以後，個股和主動 ETF 也可能跌得更多。",
    "2008 年那次更慘。那時還沒有正二，用模擬的算：全部跟規則最多跌 64.7%，一半一半跌 60.6%，一直拿 0050 跌 55.8%。",
    "借錢買 0050 湊到 150% 的話，近十年最多比買的那天少大約 50%，2008 年會少大約 84%。規則轉保守卻沒把正二換掉，近十年最多跌 43%，2008 年大約 70%。"];
  if (key === "cash_min") return ["規則本身不留現金，算不出有根據的比例，所以不訂。想留現金可以自己填。", "研究試過規則只放 75%、留 25% 現金，每個月調回一次：最多跌 35.4%，每年 23.2%。一年才調一次的話，大約跌 39.8%。"];
  return ["照一般預備金 3 到 6 個月的做法取多的，用來應付一時沒收入，不是回測算出來的。", "沒算生活費。2015 年以後照規則做，最久約 22 個月才回到高點，2008 年那次模擬約 38 個月，這條撐不到那麼久。"];
}

// 曝險上限白話：大盤跌三成時大約賠掉淨資產的幾 %
export const lineMeans = (max) => (max > 0 ? `押到 ${N(max, 1)}%：大盤跌 30%，淨資產大約少 ${N(max * 0.3, 1)}%` : "");
// 大到沒有意義的百分比（淨資產快歸零）不寫一長串
export const pctText = (x, d = 1) => (x == null ? "—" : x > 9.99 ? "超過 999%" : `${N(x * 100, d)}%`);

const over = (now, max) => now - max > 0.05, under = (now, min) => min - now > 0.05;
// 三條風險線。state：over 超過、ok 在線內、unset 不設、wait 還不能比（text 說缺什麼）、na 用不到
// plan＝照策略訂的（planLines）；set＝你自己改過的，有改就用你的
export function lines(w, set, plan = {}) {
  // 有股票沒算進去時不能說「在線內」：少算一檔正二，曝險會低很多
  const s = set || {}, wait = !w.cashKnown ? "先填現金才能比" : w.needFx ? "讀不到美元匯率，先不比"
    : w.lost.length ? `${w.lost.join("、")} 還沒有收盤價，先不比` : w.split.length ? `${w.split.join("、")} 的分割還沒登記，先不比` : "";
  const debtWait = wait || (!w.loansKnown ? "先填信貸才能比（沒有就按「沒有」）" : "");
  const ratio = w.ratio == null ? null : w.ratio * 100, share = w.cashShare == null ? null : w.cashShare * 100;
  const out = [];
  const mine = (k) => s[k] != null, lim = (k) => s[k] ?? plan[k] ?? null, whose = (k) => (mine(k) ? "你改的" : "暫定的");
  const max = lim("exposure_max"), min = lim("cash_min"), least = lim("months_min");
  const add = (key, name, limit, now, waitText, bad, text, nowText) => {
    if (key === "exposure_max" && limit == null && plan.noRule) waitText ||= "讀不到 ETF 換檔規則的狀態，先不比";
    const state = limit == null && !(key === "exposure_max" && plan.noRule) ? "unset" : waitText ? "wait" : bad ? "over" : "ok";
    out.push({ key, name, limit: limit ?? null, mine: mine(key), follows: key === "exposure_max" && !mine(key) && !!plan.follows, state, wait: !!waitText, now, nowText: waitText || nowText, text: state === "over" ? text : state === "wait" ? `「${name}」這次沒比：${waitText}` : "" });
  };
  const broke = w.net <= 0 && w.exposure > 0;
  const nothing = w.assets > 0 ? "" : "還沒有資產可以比";
  add("exposure_max", "實際曝險上限", max, ratio, debtWait || nothing, broke || (ratio != null && over(ratio, max)),
    broke ? `淨資產是${w.net < 0 ? "負的" : " 0"}，還有 ${moneyIn(w.exposure)} 跟著大盤漲跌，超過${whose("exposure_max")}上限 ${N(max, 1)}%` : `實際曝險是淨資產的 ${pctText(w.ratio)}，超過${whose("exposure_max")}上限 ${N(max, 1)}%`,
    broke ? `淨資產是${w.net < 0 ? "負的" : " 0"}` : pctText(w.ratio));
  add("cash_min", "現金最少占總資產", min, share, wait || nothing, share != null && under(share, min),
    `現金占總資產 ${N(share, 1)}%，低於${whose("cash_min")} ${N(min, 1)}%`, share == null ? "—" : `${N(share, 1)}%`);
  // 這條只跟現金和信貸有關：股票缺價、沒登記分割都照樣比
  const moneyWait = !w.cashKnown ? "先填現金才能比" : w.cashFx ? "讀不到美元匯率，先不比" : !w.loansKnown ? "先填信貸才能比（沒有就按「沒有」）" : "";
  const m = w.months, monthsWait = moneyWait || (w.noMonthly.length ? `${w.noMonthly.join("、")} 沒填每月還多少，先不比` : "");
  if (w.loansKnown && !w.owes) out.push({ key: "months_min", name: "現金最少夠付信貸", limit: least, mine: mine("months_min"), state: "na", now: null, nowText: "沒有信貸", text: "" });
  else {
    const clear = w.cash >= w.debt; // 現金夠一次還清：不用再比幾個月（快還完時才不會誤報）
    add("months_min", "現金最少夠付信貸", least, m, moneyWait || (clear ? "" : monthsWait), !clear && m != null && under(m, least),
      `現金夠付 ${N(m, 1)} 個月的信貸，${mine("months_min") ? `低於你改的 ${N(least, 1)} 個月` : `不到暫定的 ${N(least, 1)} 個月`}`, clear ? "夠全部還清" : m == null ? "—" : `${N(m, 1)} 個月`);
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
  // 「怎麼跌都在線內」會讓人太放心：一起說那時淨資產少多少
  if (!down && !up) return l.key === "exposure_max" ? `大盤跌 ${FAR}% 也不會碰到上限，但淨資產大約少 ${pctText(crash(w, FAR / 100).share, 0)}` : "";
  const flips = l.follows ? "（規則沒換的話）" : "";
  return `大盤${[down && `再跌大約 ${down}%`, up && `再漲大約 ${up}%`].filter(Boolean).join("，或")}，就${say}${flips}`;
}

// 一行說完風險線現在怎樣
export function linesText(list) {
  const n = (k) => list.filter((l) => l.state === k).length, set = list.filter((l) => ["over", "ok", "wait"].includes(l.state)).length;
  if (!set) return "沒有風險線可以比";
  if (n("ok") === set) return `${set} 條風險線都在線內`;
  if (n("wait") === set) return `風險線還沒比：${[...new Set(list.filter((l) => l.state === "wait").map((l) => l.nowText))].join("；")}`;
  return `${set} 條風險線：${[["over", "條超過"], ["wait", "條沒比"], ["ok", "條在線內"]].filter(([k]) => n(k)).map(([k, t]) => `${n(k)} ${t}`).join("、")}`;
}

// 記過買賣，還沒說現金跟著改了（後端 money.unsettled）：買了沒扣，淨資產和占比看起來都會比真的好
export function askText(d) {
  const a = d?.unsettled;
  if (!a) return "";
  const some = a.stocks.slice(0, 3).join("、") + (a.stocks.length > 3 ? ` 等 ${a.stocks.length} 檔` : "");
  return `${shortDay(a.day)} 記過 ${some} 的買賣，現金跟著改了嗎？${a.due ? `錢可能 ${shortDay(a.due)} 才扣或入帳，照銀行餘額填的話，要先自己加減` : "沒改的話，淨資產和曝險都不準"}`;
}

// 填的日子太舊：在線內也不能太放心
export function staleText(d, today) {
  const cash = (d?.cash || []).filter((c) => c.amount).map((c) => c.on).sort(), loans = (d?.loans || []).filter((c) => c.left).map((c) => c.on).sort();
  const old = (day) => (Date.parse(today) - Date.parse(day)) / 864e5 > OLD_DAYS, out = [];
  if (cash.length && old(cash[0])) out.push(`有現金還是 ${shortDay(cash[0])} 填的`);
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

// 要提醒的事：超過風險線、和規則不一樣。資產頁最上面、今天頁、紅點都用這一份
// flip：規則就是最新這天換的
export function warnings({ holdings, data, target = null, date = null, flip = false }) {
  const out = [], ask = askText(data);
  if (ask) out.push({ key: "cash-ask", to: "/money", text: ask });
  // 有線卻沒辦法比的也要說，不然看起來像沒事。同一個原因的寫在一起
  const w = data && wealth(holdings, data), list = data ? lines(w, data.lines, planLines(target, flip, w.owes)) : [];
  // 還沒開始填的人不用每天提醒他來填
  const blank = data && data.cash == null && data.loans == null && !list.some((l) => l.mine), waits = blank ? [] : list.filter((l) => l.state === "wait");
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
