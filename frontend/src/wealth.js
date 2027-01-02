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
  // 薪水、每月花費（12/29）。花費沒填、或全是 0 就是 null，不當成「沒有花費」；美元的照現在匯率
  const costs = d?.budget?.costs?.some((c) => c.amount > 0) ? d.budget.costs : null, costFx = !rate && (costs || []).some((c) => c.ccy === "USD" && c.amount);
  const living = costs && !costFx ? costs.reduce((s, c) => s + c.amount * (c.ccy === "USD" ? rate : 1), 0) : null;
  const spend = living == null || noMonthly.length ? null : living + monthly, pay = d?.budget?.pay ?? null;
  const exposure = items.reduce((s, x) => s + x.value * x.lev, 0);
  return { tw, us, cash, assets, debt, net, items, exposure, rate, fxDate: d?.fx?.date || null, needFx, cashFx, lost: [...new Set(lost)], split: [...new Set(split)],
    cashKnown: d?.cash != null, loansKnown: d?.loans != null, filled: d?.cash != null && d?.loans != null, owes: owed.length > 0, monthly, noMonthly, pay, costs, costFx, living, spend, spare: pay == null || spend == null || d?.loans == null ? null : pay - spend, interest, noRate,
    ratio: net > 0 ? exposure / net : null, cashShare: assets > 0 ? cash / assets : null,
    months: owed.length && monthly > 0 && !noMonthly.length ? cash / monthly : null, // 只算信貸
    // 沒有薪水的話，現金撐幾個月（信貸加每月花費）。信貸最多還到還清，快還完時才不會誤報
    last: spend > 0 ? (cash / spend) * monthly <= debt ? cash / spend : (cash - debt) / living : null };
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

// 大盤跌 x 之後，一檔還剩幾成。正二不能直接乘 2：跌五成不會歸零，但盤整會多賠。
// 用過去六次大跌（0050 跌 21% 到 56%）正二實際剩多少去對，剩下的大約是 (1−x) 的 2.2 次方：跌三成剩 46%、跌五成剩 22%。
// 2015、2020、2022、2025、2026 是真的 00631L，2008 是模擬的。其他倍數照同一個比例推（沒對過）。反向的照倍數直接加
const DEEP = 1.1;
export const remain = (lev, x) => (lev > 1 ? (1 - x) ** (lev * DEEP) : Math.max(0, 1 - lev * x));
// 信貸不會跟著變少，所以看淨資產剩多少
export function crash(w, x) {
  const loss = w.items.reduce((s, h) => s + h.value * (1 - remain(h.lev, x)), 0);
  return { x, loss, left: w.net - loss, share: w.net > 0 ? loss / w.net : null };
}
// 大盤再跌多少（0~1），賣光股票加上現金就不夠還信貸。現在就不夠是 0；怎麼跌都夠（沒信貸、現金就夠還）是 null
// 一格一格往下找第一次不夠的地方：反向 ETF 會讓淨資產跌了又漲，只看頭尾會漏掉
export function bust(w) {
  if (!w.owes || w.cash >= w.debt) return null;
  if (w.net <= 0) return 0;
  for (let k = 1; k <= 100; k += 1) {
    if (crash(w, k / 100).left > 0) continue;
    let lo = (k - 1) / 100, hi = k / 100;
    for (let i = 0; i < 30; i += 1) { const m = (lo + hi) / 2; if (crash(w, m).left > 0) lo = m; else hi = m; }
    return hi;
  }
  return null;
}
// 0050 全部換成正二的話（規則轉積極時的做法）
export const allTwice = (w) => ({ ...w, items: w.items.map((h) => (h.id === "0050" ? { ...h, lev: 2 } : h)) });

// ── 風險線（使用者 12/29：照我現有情況重新評估）。你自己改過的優先，伺服器只存改過的 ──
// 會逼人在低點賣股票的是付不出信貸，不是股價下跌，所以看兩件事：現金撐多久、跌多深會賠光。
// 標準都是判斷，不是回測算的：每月花費有填，就看沒有薪水能撐幾個月，3 個月是第一步（一般預備金說 3 到 6 個月，6 個月對他太遠，股票也賣得掉）；
// 花費還沒填，只看信貸，用 6 個月。0050 從最高點跌 56%（2008 年那次）還不會倒欠。
// 用 0050 的價格、從最高點算，不用「再跌幾 %」：再跌幾 % 會越跌越難看，等於叫人在低點賣；價格只會因為還信貸、存錢、買賣而變。
// 以前的「曝險 100% 以下」拿掉：有信貸時就算只拿 0050 也達不到，等於永遠亮著
export const MONTHS = 6, STEP = 3, FALL = 0.56;
// today＝/api/today：0050 現在的價格、最高點。讀不到就 null，那條先不比
export function etfOf(today) {
  const price = today?.core?.prices?.["0050"], peak = today?.core?.peak;
  return price > 0 && peak?.price > 0 ? { price, peak: Math.max(price, peak.price), limit: Math.floor(Math.max(price, peak.price) * (1 - FALL) + 1e-6) } : null;
}
const NO_ETF = "0050 股價載入失敗"; // 只在資產頁說：今天頁自己會說資料讀不到，剛上線、後端還在睡時也不要多亮一個紅點
const bustPrice = (w, etf) => { const b = bust(w); return b == null ? null : Math.ceil(etf.price * (1 - b)); };

// 大到沒有意義的百分比（淨資產快歸零）不寫一長串
export const pctText = (x, d = 1) => (x == null ? "—" : x > 9.99 ? "超過 999%" : `${N(x * 100, d)}%`);

// 變化圖每一天：那天大盤跌 10%，淨資產少幾 %＝曝險的十分之一（跌 10% 以內，正二乘 2 夠準）
export const tenth = (ratio) => (ratio == null ? "—" : ratio > 9.99 ? "超過 99%" : `${N(ratio * 10, 1)}%`);

const over = (now, max) => now - max > 0.05, under = (now, min) => min - now > 0.05;
// 風險線。state：over 沒到標準、ok 有到、wait 還不能比（text 說缺什麼）、na 用不到
// set＝你自己改過的，有改就用你的。曝險上限、現金占比網站不訂，以前自己填過的才列
export function lines(w, set, etf = null) {
  // 有股票沒算進去時不能說「有到標準」：少算一檔正二，會差很多
  const s = set || {}, wait = !w.cashKnown ? "請先填寫現金" : w.needFx ? "美元匯率載入失敗"
    : w.lost.length ? `${w.lost.join("、")} 尚無收盤價` : w.split.length ? `${w.split.join("、")} 的股票分割尚未新增` : "";
  const debtWait = wait || (!w.loansKnown ? "請先填寫信貸（沒有請按「沒有信貸」）" : "") || (w.assets > 0 ? "" : "尚無資產資料");
  const out = [], none = w.loansKnown && !w.owes; // 沒有信貸：這兩條都用不到，不列（自己訂過的才列）
  const add = (key, name, limit, now, waitText, bad, text, nowText) => {
    const mine = s[key] != null, state = waitText ? "wait" : bad ? "over" : "ok";
    out.push({ key, name, limit, mine, state, wait: !!waitText, now, nowText: waitText || nowText, text: state === "over" ? text : state === "wait" ? `「${name}」無法計算：${waitText}` : "" });
  };
  // 這條只跟現金和信貸有關：股票缺價、沒登記分割都照樣比
  const moneyWait = !w.cashKnown ? "請先填寫現金" : w.cashFx ? "美元匯率載入失敗" : !w.loansKnown ? "請先填寫信貸（沒有請按「沒有信貸」）" : "";
  const lost1 = w.noMonthly.length ? `${w.noMonthly.join("、")} 未填月付金` : "";
  if (w.costs) {
    // 有填每月花費：連生活費一起算
    const least = s.months_min ?? STEP, m = w.last;
    add("months_min", "現金夠付幾個月生活費和信貸", least, m, moneyWait || lost1 || (w.costFx ? "美元匯率載入失敗" : ""), m != null && under(m, least),
      `現金只夠付 ${N(m, 1)} 個月的生活費和信貸，低於${s.months_min != null ? "自訂" : ""}標準 ${N(least, 1)} 個月`, m == null ? "—" : `${N(m, 1)} 個月`);
  } else if (none) {
    if (s.months_min != null) out.push({ key: "months_min", name: "現金夠繳幾個月信貸", limit: s.months_min, mine: true, state: "na", now: null, nowText: "無信貸", text: "" });
  } else {
    const least = s.months_min ?? MONTHS, m = w.months, clear = w.cash >= w.debt; // 現金夠一次還清：不用再比幾個月（快還完時才不會誤報）
    add("months_min", "現金夠繳幾個月信貸", least, m, moneyWait || (clear ? "" : lost1), !clear && m != null && under(m, least),
      `現金只夠繳 ${N(m, 1)} 個月信貸，低於${s.months_min != null ? "自訂" : ""}標準 ${N(least, 1)} 個月`, clear ? "夠全部還清" : m == null ? "—" : `${N(m, 1)} 個月`);
  }
  if (!none) {
    // 現金就夠還清、或現在就不夠還：不用等股價
    const sure = w.cashKnown && w.loansKnown && !w.cashFx && w.cash >= w.debt, sunk = !wait && w.loansKnown && w.net < 0;
    const waitText = sure || sunk ? "" : wait || (!w.loansKnown ? "請先填寫信貸（沒有請按「沒有信貸」）" : "") || (etf ? "" : NO_ETF);
    const at = waitText || sure || sunk ? null : bustPrice(w, etf), max = etf?.limit ?? null;
    add("bust", `0050 跌到多少還不清信貸${etf ? `（收盤價 ${N(etf.price, 2)} 元）` : ""}`, max, at, waitText, sunk || (at != null && at > max),
      sunk ? "股票全部賣掉加上現金，現在就已經還不清信貸" : `0050 跌到 ${at} 元時，股票全部賣掉加上現金也還不清信貸，標準是 ${max} 元以下`, sunk ? "現在就還不清" : at == null ? "不會" : `${at} 元`);
  }
  if (s.exposure_max != null) {
    const ratio = w.ratio == null ? null : w.ratio * 100, broke = w.net <= 0 && w.exposure > 0;
    add("exposure_max", "曝險比例", s.exposure_max, ratio, debtWait, broke || (ratio != null && over(ratio, s.exposure_max)),
      `曝險比例${broke ? "" : ` ${pctText(w.ratio)}，`}超過自訂上限 ${N(s.exposure_max, 1)}%`, broke ? "淨資產為負" : pctText(w.ratio));
  }
  if (s.cash_min != null) {
    const share = w.cashShare == null ? null : w.cashShare * 100;
    add("cash_min", "現金占總資產", s.cash_min, share, wait || (w.assets > 0 ? "" : "尚無資產資料"), share != null && under(share, s.cash_min),
      `現金占總資產 ${N(share, 1)}%，低於自訂下限 ${N(s.cash_min, 1)}%`, share == null ? "—" : `${N(share, 1)}%`);
  }
  return out;
}

// 沒到標準還差多少錢。存現金、每月還掉的信貸都算；股價變了會跟著變。只算，不說該怎麼做
export function gapText(w, l, etf = null) {
  if (l.state !== "over") return "";
  const gap = l.key === "months_min" ? (w.costs ? l.limit * w.living : 0) + Math.min(l.limit * w.monthly, w.debt) - w.cash
    : l.key === "bust" && etf ? -crash(w, Math.max(0, 1 - l.limit / etf.price)).left : 0;
  if (!(gap >= 1)) return "";
  // 有填薪水：照每月剩的錢存，要多久。剩的是 0 或負的就到不了
  const far = l.key !== "months_min" || w.spare == null ? "" : w.spare > 0 ? `，照每月結餘大約要 ${N(Math.ceil(gap / w.spare))} 個月` : "，但目前每月沒有結餘";
  return `還差 ${moneyIn(gap)}${far}`;
}

// 記過買賣，還沒說現金跟著改了（後端 money.unsettled）：買了沒扣，淨資產和占比看起來都會比真的好
export function askText(d) {
  const a = d?.unsettled;
  if (!a) return "";
  const some = a.stocks.slice(0, 3).join("、") + (a.stocks.length > 3 ? ` 等 ${a.stocks.length} 檔` : "");
  return `${shortDay(a.day)} 有 ${some} 的買賣紀錄，現金餘額更新了嗎？${a.due ? `交割款可能 ${shortDay(a.due)} 才扣款或入帳，照銀行餘額填的話，請先扣掉買進的錢、加上賣出的錢` : "沒更新的話，淨資產和風險檢查會不正確"}`;
}

// 填的日子太舊：在線內也不能太放心
export function staleText(d, today) {
  const cash = (d?.cash || []).filter((c) => c.amount).map((c) => c.on).sort(), loans = (d?.loans || []).filter((c) => c.left).map((c) => c.on).sort();
  const old = (day) => (Date.parse(today) - Date.parse(day)) / 864e5 > OLD_DAYS, out = [];
  if (cash.length && old(cash[0])) out.push(`部分現金餘額是 ${shortDay(cash[0])} 填的，請更新`);
  if (loans.length && old(loans[0])) out.push(`部分貸款餘額是 ${shortDay(loans[0])} 填的，還沒扣掉之後的還款，請更新`);
  return out.join("；");
}

// 登記的 0050、00631L 和 ETF 換檔規則現在的狀態一不一樣。target＝規則現在拿哪一檔。
// flipped：規則剛換的那天
export function ruleMatch(holdings, target, flipped = "") {
  const has = (id) => (holdings || []).some((h) => h.stock_id === id && h.shares > 0);
  const base = has("0050"), twice = has("00631L"), mine = [base && "0050", twice && "00631L"].filter(Boolean).join("、");
  if (target !== "0050" && target !== "00631L") return { state: "wait", mine, text: "ETF 轉換策略資料載入失敗" };
  // 連原因一起說，2% 要寫（規則離線 2% 以內不換，只寫跌破會以為一破就要換）：12/27 兩個第一次看的人都看不懂「換檔規則現在拿 0050」
  const now = `加權指數${flipped ? ` ${shortDay(flipped)} ` : ""}${target === "0050" ? "跌破" : "站上"} 200 日線 2% 以上，ETF 轉換策略${flipped ? "改為持有" : "目前持有"}${target === "00631L" ? "正2（00631L）" : " 0050"}`;
  if (!base && !twice) return { state: "na", mine, text: "" };
  if (target === "0050") return twice ? { state: "off", mine, text: `${now}，你還持有正2（00631L）` } : { state: "ok", mine, text: "" };
  // 規則拿正二、兩檔都有：規則只說拿哪一檔、沒說放多少，不能說一致，也不能說不一致
  return twice ? { state: base ? "both" : "ok", mine, text: "" } : { state: "off", mine, text: `${now}，你只持有 0050` };
}

// 要提醒的事：超過風險線、和規則不一樣。今天頁、紅點用整份，資產頁只挑現金和沒比的
// flip：規則就是最新這天換的
export function warnings({ holdings, data, target = null, date = null, flip = false, etf = null }) {
  const out = [], ask = askText(data);
  if (ask) out.push({ key: "cash-ask", to: "/money", text: ask });
  // 有線卻沒辦法比的也要說，不然看起來像沒事。同一個原因的寫在一起
  const w = data && wealth(holdings, data), list = data ? lines(w, data.lines, etf) : [];
  // 還沒開始填的人不用每天提醒他來填
  const blank = data && data.cash == null && data.loans == null && !list.some((l) => l.mine), waits = blank ? [] : list.filter((l) => l.state === "wait" && l.nowText !== NO_ETF);
  if (waits.length) out.push({ key: "line-wait", to: "/money", text: `風險檢查有 ${waits.length} 項無法計算：${[...new Set(waits.map((l) => l.nowText))].join("；")}` });
  for (const l of list) if (l.state === "over") out.push({ key: `line-${l.key}`, to: "/money", text: l.text });
  const r = ruleMatch(holdings, target, flip ? date : "");
  // 規則的回測沒有借錢：有信貸的人全部換正二，跌得淺很多就會還不清，提醒他換的那句要一起說
  const all = r.state === "off" && target === "00631L" && etf && w?.net > 0 && list.some((l) => l.key === "bust" && !l.wait) ? bustPrice(allTwice(w), etf) : null;
  const more = all != null && all > etf.limit ? `。你有信貸，如果全部改成正2，0050 跌到 ${all} 元就會還不清信貸，標準是 ${etf.limit} 元以下` : "";
  if (r.state === "off") out.push({ key: "rule-off", text: r.text + more }); // 沒有 to：沒有哪一頁看得到這件事，點過去只會找不到
  return out;
}

// 哪幾檔、哪些錢沒算進去
export function missingText(w) {
  const out = [];
  if (w.needFx) out.push("美元匯率載入失敗，美股和美元現金沒有算進去");
  if (w.lost.length) out.push(`${w.lost.join("、")} 尚無收盤價，沒有算進去`);
  if (w.split.length) out.push(`${w.split.join("、")} 有股票分割或減資尚未新增，金額可能不正確`);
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
  if (!t) return "必填";
  if ((t.normalize("NFKC").match(/\d/g) || []).length >= 6) return "請填銀行名稱，不要填帳號";
  return t.length > 20 ? "最多 20 個字" : "";
}

// 填了超過一個月，要重看一次
export const isOld = (x, today) => (Date.parse(today) - Date.parse(x.on)) / 864e5 > OLD_DAYS;
