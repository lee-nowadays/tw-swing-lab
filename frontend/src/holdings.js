// 持倉的金額：市值、成本金額、損益。台股（NT$）和美股（US$）分開加總，沒有收盤價的那檔不算進損益，另外說原因。
// 使用者 12/22：「為什麼不直接用股數就好，然後我的金額為什麼不顯示?」
export const isUs = (id) => /^[A-Za-z]/.test(String(id || ""));

export const sharesText = (n) => (n > 0 ? `${Math.round(n).toLocaleString("zh-TW")} 股` : "0 股");

// 台股賣掉要付的手續費（打折後，整股最低 20 元、零股最低 1 元）和證交稅（ETF 0.1%、股票 0.3%）
// 券商 App 的「未實現損益」多半是扣掉這些估出來的，網站跟著扣，數字才對得起來（獨立審查 e-6）
export const FEE_RATE = 0.001425;
export function sellCost(stockId, shares, px, discount = 0.6) {
  if (isUs(stockId) || !(shares > 0) || !(px > 0)) return 0;
  const gross = shares * px;
  const fee = Math.max(shares >= 1000 ? 20 : 1, Math.floor(gross * FEE_RATE * (discount || 1)));
  const tax = Math.floor(gross * (String(stockId).startsWith("00") ? 0.001 : 0.003));
  return fee + tax;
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

// 沒有價格的原因（只說看得到的事）
export function missingReason(h) {
  if (h.close != null) return "";
  return isUs(h.stock_id) || h.market === "us"
    ? "還沒有收盤價：新加的美股要等下一次美股更新才有"
    : "還沒有收盤價：資料庫找不到這個代號的價格，請確認代號";
}

export function totals(list, discount = 0.6) {
  const out = {};
  for (const h of list) {
    const m = h.market === "us" || isUs(h.stock_id) ? "us" : "tw";
    const t = (out[m] ||= { market: m, n: 0, value: 0, costAmt: 0, pnl: 0, priced: 0, missing: [], noCost: [] });
    const a = amounts(h, discount);
    t.n += 1;
    if (a.value == null) { t.missing.push(h.stock_id); continue; }
    t.priced += 1;
    t.value += a.value;
    if (a.pnl == null) { t.noCost.push(h.stock_id); continue; }
    t.costAmt += a.costAmt;
    t.pnl += a.pnl;
  }
  for (const t of Object.values(out)) t.ret = t.costAmt ? t.pnl / t.costAmt : null;
  return out;
}

// NT$／US$ 金額：+12,345 這種寫法
export function signedMoney(x, unit = "NT$") {
  if (x == null) return "—";
  const v = Math.round(x);
  return `${v > 0 ? "+" : v < 0 ? "−" : ""}${unit}${Math.abs(v).toLocaleString("zh-TW")}`;
}
export function moneyIn(x, unit = "NT$") {
  if (x == null) return "—";
  return `${unit}${Math.round(x).toLocaleString("zh-TW")}`;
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
export const parseMoney = (s) => {
  const x = Number(String(s || "").replace(/[,\s，元]/g, ""));
  return s === "" || Number.isNaN(x) ? null : x;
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
