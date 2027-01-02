// 持倉的金額：市值、成本金額、損益。台股（NT$）和美股（US$）分開加總，沒有收盤價的那檔不算進損益，另外說原因。
// 使用者 12/22：「為什麼不直接用股數就好，然後我的金額為什麼不顯示?」
export const isUs = (id) => /^[A-Za-z]/.test(String(id || ""));

export const sharesText = (n) => (n > 0 ? `${Math.round(n).toLocaleString("zh-TW")} 股` : "0 股");

// 台股賣掉要付的手續費（打折後，整股最低 20 元、零股最低 1 元）和證交稅（ETF 0.1%、股票 0.3%）
// 券商 App 的「未實現損益」多半是扣掉這些估出來的，網站跟著扣，數字才對得起來（獨立審查 e-6）
export { FEE_RATE } from "./fees.js";
import { fee as feeOf, sellTax } from "./fees.js";
import { nearDay, shortDay } from "./dates.js";
import { cleanNumber, numberProblem } from "./fields.js";
export function sellCost(stockId, shares, px, discount = 0.6) {
  if (isUs(stockId) || !(shares > 0) || !(px > 0)) return 0;
  const gross = shares * px;
  return feeOf(gross, shares, discount) + sellTax(gross, stockId);
}

export function amounts(h, discount = 0.6) {
  const shares = Number(h.shares) || 0;
  const close = h.close == null ? null : Number(h.close);
  const cost = h.cost == null || h.cost === "" ? null : Number(h.cost);
  const value = close != null ? close * shares : null;
  const costAmt = cost != null ? cost * shares : null;
  const fees = value != null ? sellCost(h.stock_id, shares, close, discount) : 0;
  const pnl = value != null && costAmt != null ? value - fees - costAmt : null;
  return { shares, close, cost, value, costAmt, fees, pnl, ret: pnl != null && costAmt ? pnl / costAmt : null };
}

// 同一檔的幾筆合起來：市值和股數算全部，賺賠只算有填均價的那幾股（和持倉頁的合計同一個算法）
export function ofStock(rows, close, discount = 0.6) {
  const withCost = rows.filter((h) => h.cost != null);
  const shares = rows.reduce((s, h) => s + h.shares, 0);
  const cs = withCost.reduce((s, h) => s + h.shares, 0);
  const cost = cs ? withCost.reduce((s, h) => s + h.cost * h.shares, 0) / cs : null;
  const a = amounts({ stock_id: rows[0]?.stock_id, shares: cs, cost, close }, discount);
  return { shares, cost, value: close != null ? close * shares : null, pnl: a.pnl, ret: a.ret };
}

// 沒有價格的原因（只說看得到的事）
export function missingReason(h) {
  if (h.close != null) return "";
  return isUs(h.stock_id) || h.market === "us"
    ? "還沒有收盤價：新加的美股要等下一次美股更新才有"
    : h.name ? "還沒有收盤價" : "還沒有收盤價：資料庫找不到這個代號的價格，請確認代號";
}
// 收盤碰到自己設的停損價：只寫碰到了，不寫賣（網站不對真錢做買賣建議）。
// 分割還沒登記的（h.split，look.js）停損價還是分割前的，不能拿來比
export const stopHit = (h) => !h.split && h.close != null && h.stop > 0 && Number(h.close) <= Number(h.stop);

// 收盤價停在比較早那天的（下市、停牌、那天沒抓到）：和同一個市場裡最新的那天比，台股和美股分開。
// twDay：網站台股資料到哪一天；只登記那一檔、沒有別檔可以比時用得到
const marketOf = (h) => (h.market === "us" || isUs(h.stock_id) ? "us" : "tw");
const closeDay = (h) => (h.close != null && h.close_date ? String(h.close_date).slice(0, 10) : "");
export function oldCloses(list, twDay = "") {
  const last = { tw: String(twDay || "").slice(0, 10), us: "" };
  for (const h of list) if (closeDay(h) > last[marketOf(h)]) last[marketOf(h)] = closeDay(h);
  return list.filter((h) => closeDay(h) && closeDay(h) < last[marketOf(h)]);
}

export function totals(list, discount = 0.6, twDay = "") {
  const out = {};
  for (const h of list) {
    const m = marketOf(h);
    const t = (out[m] ||= { market: m, n: 0, value: 0, costAmt: 0, pnl: 0, priced: 0, missing: [], noCost: [], old: [], split: [] });
    const a = amounts(h, discount);
    t.n += 1;
    if (h.split) t.split.push(h.stock_id); // 照樣算在總額裡，只是要說
    if (a.value == null) { t.missing.push(h.stock_id); continue; }
    t.priced += 1;
    t.value += a.value;
    if (a.pnl == null) { t.noCost.push(h.stock_id); continue; }
    t.costAmt += a.costAmt;
    t.pnl += a.pnl;
  }
  for (const h of oldCloses(list, twDay)) out[marketOf(h)].old.push({ id: h.stock_id, day: closeDay(h) }); // 照樣算在總額裡，只是要說
  for (const t of Object.values(out)) t.ret = t.costAmt ? t.pnl / t.costAmt : null;
  return out;
}

// 最近那一天賺賠多少（後端的 day、day_pnl、day_base，同一個市場的幾檔）。不知道的（null）不能當 0，列在 unknown；
// 收盤停在更早那天的、缺價的、分割還沒登記的也不算，那些 gapsText 本來就會說。一檔都不知道（或舊後端沒有這幾欄）回 null，整個不顯示
export function dayTotal(list) {
  const on = (h) => String(h.day || "").slice(0, 10), day = list.map(on).sort().at(-1);
  const fresh = list.filter((h) => day && on(h) === day && !h.split), known = fresh.filter((h) => h.day_pnl != null);
  if (!known.length) return null;
  const sum = (k) => known.reduce((s, h) => s + Number(h[k]), 0), base = known.every((h) => h.day_base != null) ? sum("day_base") : 0, pnl = sum("day_pnl");
  return { day, pnl, ret: base > 0 ? pnl / base : null, unknown: fresh.filter((h) => h.day_pnl == null && h.close != null).map((h) => h.stock_id) };
}

// 台股＋美股換成台幣加起來：只換算今天的市值。fx＝{ rate 一美元換多少台幣, date }。沒有美股、或都還沒有價格就不用這張卡（null）
export function inTwd(list, fx) {
  const t = totals(list), us = t.us?.priced ? t.us.value : 0, tw = t.tw?.priced ? t.tw.value : 0;
  if (!us) return null;
  if (!(fx?.rate > 0)) return { us, tw, rate: null };
  const usTwd = us * fx.rate, sum = tw + usTwd;
  return { us, tw, usTwd, sum, share: usTwd / sum, rate: fx.rate, date: fx.date, missing: [...(t.tw?.missing || []), ...t.us.missing] };
}

// 總額卡上，哪幾檔沒算進去、為什麼（checker 中-3：沒填均價的只算進市值，三個數字會湊不起來）
export function gapsText(t, day = null) {
  const out = [];
  if (t.missing.length) out.push(`${t.missing.join("、")} 沒有股價，沒算進去`);
  if (t.noCost.length) out.push(`${t.noCost.join("、")} 沒填均價，賺賠沒算`);
  for (const day of new Set((t.old || []).map((x) => x.day))) { // 同一天的寫在一起
    out.push(`${t.old.filter((x) => x.day === day).map((x) => x.id).join("、")} 只有 ${shortDay(day)} 的收盤價`);
  }
  if (day?.unknown.length) out.push(`${day.unknown.join("、")} 的 ${nearDay(day.day)} 賺賠還不知道，沒算`);
  if (t.split?.length) out.push(`${t.split.join("、")} 的分割或減資還沒登記，市值和賺賠不準`);
  return out.length ? `（${out.join("；")}）` : "";
}

// 現價是哪一天的收盤：台股、美股日期不同時分開寫。today＝/api/today（應該要有哪一天的）：比那天舊的 old 是 true，畫面標橘色
export function closeParts(list, today = null) {
  const want = { tw: today?.expected, us: today?.us?.expected };
  const one = (m) => {
    const days = [...new Set(list.filter((h) => h.close_date && marketOf(h) === m).map((h) => String(h.close_date).slice(0, 10)))].sort();
    return { text: days.map((d) => shortDay(d)).join("、"), old: !!days.length && !!want[m] && days.at(-1) < want[m] };
  };
  const tw = one("tw"), us = one("us");
  if (tw.text && us.text && (tw.text !== us.text || tw.old !== us.old)) return [{ ...tw, text: `台股 ${tw.text}` }, { ...us, text: `美股 ${us.text}` }];
  return [tw, us].filter((x) => x.text).slice(0, 1);
}
export const closeDays = (list) => closeParts(list).map((x) => x.text).join("、");

// NT$／US$ 金額：+12,345 這種寫法
export function signedMoney(x, unit = "NT$") {
  if (x == null) return "—";
  const v = Math.round(x);
  return `${v > 0 ? "+" : v < 0 ? "−" : ""}${unit}${Math.abs(v).toLocaleString("zh-TW")}`;
}
// 美元寫到分：配息常常只有幾毛，四捨五入會變成 US$0
export function moneyIn(x, unit = "NT$") {
  if (x == null) return "—";
  if (unit === "US$") {
    const c = Math.round(x * 100) / 100;
    return `${unit}${c.toLocaleString("zh-TW", { minimumFractionDigits: Number.isInteger(c) ? 0 : 2 })}`;
  }
  return `${unit}${Math.round(x).toLocaleString("zh-TW")}`;
}

// 一筆賣出的賺賠：台幣到元、美元到分。小到寫出來是 0 的就是 0（不寫正負、不上色）
export const roundIn = (x, unit) => (x == null ? null : unit === "US$" ? Math.round(x * 100) / 100 : Math.round(x));
export function signedIn(x, unit = "NT$") {
  const v = roundIn(x, unit);
  return v == null ? "—" : `${v > 0 ? "+" : v < 0 ? "−" : ""}${moneyIn(Math.abs(v), unit)}`;
}

// 賣出紀錄：一筆的賺賠，和全部的合計。台股、美股不能加在一起：有台股就寫台股的，只賣過美股才寫美元的。
// 都不知道賺賠（沒填均價）回 null，不是賺 0
export const tradePnl = (t) => signedIn(t.pnl, t.market === "us" ? "US$" : "");
export function realizedTotal(trades) {
  const known = (us) => trades.filter((t) => (t.market === "us") === us && t.pnl != null);
  const us = !known(false).length, list = known(us);
  if (!list.length) return null;
  const sum = list.reduce((a, t) => a + t.pnl, 0);
  return { sum, text: `${sum >= 0 ? "賺" : "賠"} ${moneyIn(Math.abs(sum), us ? "US$" : "NT$")}`, note: us ? "美股" : "台股，已扣費用" };
}

// 押了多少大盤：槓桿 ETF（代號 00 開頭、L 結尾，例如 00631L）算 2 倍，反向 ETF（R 結尾）算 −1 倍，其他算 1 倍。
// 今天頁和部位分析用同一個算法（獨立審查 e-5：以前兩頁算出不同答案）
export function leverageOf(id) {
  const s = String(id || "").toUpperCase();
  if (/^00\d{3,4}L$/.test(s)) return 2;
  if (/^00\d{3,4}R$/.test(s)) return -1;
  return 1;
}
export function marketExposure(list) {
  let value = 0, exposure = 0;
  for (const h of list) {
    if (h.market === "us" || isUs(h.stock_id) || h.close == null) continue;
    const v = Number(h.close) * Number(h.shares || 0);
    value += v;
    exposure += v * leverageOf(h.stock_id);
  }
  return { value, exposure, times: value ? exposure / value : null };
}

// 金額輸入框：顯示千分位（50,000），打字時可以有逗號
export const fmtMoney = (v) => (v == null ? "" : Math.round(v).toLocaleString("en-US"));
// 空白是 null（清掉）；看不懂的（100萬、-5）是 NaN，欄位會放回原本的數字，不能當成清掉
export const parseMoney = (s) => {
  const t = cleanNumber(s);
  return numberProblem(t) ? NaN : t ? Number(t) : null;
};

// ETF 成分透視（估算，後端 /api/etf-lookthrough）：rows＝[{ id, name, value }]（台股，市值），
// lt.etfs＝{ "0050": { leverage, holdings: [{ id, name, w }] }, ... }。個股直接算自己；有成分的 ETF 照權重 × 槓桿拆開；
// 讀不到成分的 ETF（例如主動式）列在 unknown。回傳金額由大到小，share＝占台股市值的比例（槓桿會讓加總超過 1）。
export function lookThrough(rows, lt) {
  const etfs = lt?.etfs || {};
  const m = new Map();
  const unknown = [];
  let total = 0, split = 0;
  for (const r of rows) {
    const v = r.value || 0;
    total += v;
    const e = etfs[r.id];
    if (e?.holdings?.length) {
      split += 1;
      for (const h of e.holdings) {
        const x = m.get(h.id) || { id: h.id, name: h.name, value: 0, via: new Set() };
        x.value += v * h.w * (e.leverage || 1);
        x.via.add(r.id);
        m.set(h.id, x);
      }
    } else if (/^0/.test(String(r.id))) {
      unknown.push({ id: r.id, name: r.name, value: v });
    } else {
      const x = m.get(r.id) || { id: r.id, name: r.name, value: 0, via: new Set() };
      x.value += v;
      x.via.add("自己買的");
      m.set(r.id, x);
    }
  }
  const items = [...m.values()].sort((a, b) => b.value - a.value)
    .map((x) => ({ ...x, via: [...x.via], share: total ? x.value / total : null }));
  return { items, unknown, total, split };
}
