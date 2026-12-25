// 自動產生（node make-core.mjs），不要直接改
window.HC = (() => {
"use strict";
// 手續費、證交稅只寫在這裡（12/23 審查：抄在好幾個檔案，已經開始不一致）。後端在 src/twswing/sim/engine.py 的 Costs。
const FEE_RATE = 0.001425; // 券商手續費上限，實際看折扣
const MIN_FEE_LOT = 20; // 整股最低
const MIN_FEE_ODD = 1; // 零股多數券商最低 1 元
const taxRate = (stockId) => (String(stockId).startsWith("00") ? 0.001 : 0.003); // ETF 0.1%、股票 0.3%
// 一筆手續費（券商無條件捨去到元）
const fee = (gross, shares, discount) => Math.max(shares >= 1000 ? MIN_FEE_LOT : MIN_FEE_ODD, Math.floor(gross * FEE_RATE * (discount || 1)));
// 賣出的證交稅（無條件捨去到元）
const sellTax = (gross, stockId) => Math.floor(gross * taxRate(stockId));

const feeOf = fee;
// 日期的寫法：今年只寫「12/22」，其他年寫「2025/6/1」（以前的「26/12/22」容易看成 2022 年）
function shortDay(s, thisYear = new Date().getFullYear()) {
  if (!s) return "—";
  const [y, m, d] = String(s).slice(0, 10).split("-").map(Number);
  if (!y || !m || !d) return String(s);
  return y === thisYear ? `${m}/${d}` : `${y}/${m}/${d}`;
}
// 日期選擇器：不能選今天（台灣時間）以後的日子
function ymdLocal(ts) {
  const d = new Date(ts);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

// 日期欄打字（使用者 12/24：日期卡手）：20251224、2025/12/24、2025-12-24、114/12/24、1141224、251224、12/24、1224 都認得。
// 沒寫年份＝最近一個過去的那天。看不懂或在今天之後回 ""，空白回 null。
function parseDay(text, today) {
  const s = String(text ?? "").normalize("NFKC").trim().replace(/[年月.\-\s]+/g, "/").replace(/日$/, "").replace(/^\/+|\/+$/g, "");
  if (!s) return null;
  let y, m, d;
  if (/^\d+$/.test(s)) {
    if (![4, 6, 7, 8].includes(s.length)) return "";
    d = s.slice(-2); m = s.slice(-4, -2); y = s.slice(0, -4);
  } else {
    const p = s.split("/");
    if (p.length < 2 || p.length > 3 || !p.every((x) => /^\d+$/.test(x))) return "";
    [y, m, d] = p.length === 3 ? p : ["", ...p];
  }
  if (m.length > 2 || d.length > 2 || y.length > 4 || y.length === 1) return "";
  const pad = (n) => String(Number(n)).padStart(2, "0");
  const iso = (yy) => `${yy}-${pad(m)}-${pad(d)}`;
  let out;
  if (!y) {
    const ty = Number(today.slice(0, 4));
    out = iso(iso(ty) > today ? ty - 1 : ty);
  } else {
    const n = Number(y);
    out = iso(y.length === 4 ? n : y.length === 3 ? n + 1911 : 2000 + n);
  }
  const t = new Date(`${out}T00:00:00Z`);
  if (Number.isNaN(t.getTime()) || t.toISOString().slice(0, 10) !== out || out < "1950" || out > today) return "";
  return out;
}

// 持倉的金額：市值、成本金額、損益。台股（NT$）和美股（US$）分開加總，沒有收盤價的那檔不算進損益，另外說原因。
// 使用者 12/22：「為什麼不直接用股數就好，然後我的金額為什麼不顯示?」
const isUs = (id) => /^[A-Za-z]/.test(String(id || ""));

const sharesText = (n) => (n > 0 ? `${Math.round(n).toLocaleString("zh-TW")} 股` : "0 股");

// 台股賣掉要付的手續費（打折後，整股最低 20 元、零股最低 1 元）和證交稅（ETF 0.1%、股票 0.3%）
// 券商 App 的「未實現損益」多半是扣掉這些估出來的，網站跟著扣，數字才對得起來（獨立審查 e-6）



function sellCost(stockId, shares, px, discount = 0.6) {
  if (isUs(stockId) || !(shares > 0) || !(px > 0)) return 0;
  const gross = shares * px;
  return feeOf(gross, shares, discount) + sellTax(gross, stockId);
}

function amounts(h, discount = 0.6) {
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
function missingReason(h) {
  if (h.close != null) return "";
  return isUs(h.stock_id) || h.market === "us"
    ? "還沒有收盤價：新加的美股要等下一次美股更新才有"
    : h.name ? "還沒有收盤價" : "還沒有收盤價：資料庫找不到這個代號的價格，請確認代號";
}
// 收盤碰到自己設的停損價：只寫碰到了，不寫賣（網站不對真錢做買賣建議）
const stopHit = (h) => h.close != null && h.stop > 0 && Number(h.close) <= Number(h.stop);

function totals(list, discount = 0.6) {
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

// 總額卡上，哪幾檔沒算進去、為什麼（checker 中-3：沒填均價的只算進市值，三個數字會湊不起來）
function gapsText(t) {
  const out = [];
  if (t.missing.length) out.push(`${t.missing.join("、")} 缺價未計`);
  if (t.noCost.length) out.push(`${t.noCost.join("、")} 沒填均價，賺賠沒算`);
  return out.length ? `（${out.join("；")}）` : "";
}

// 現價是哪一天的收盤：台股、美股日期不同時分開寫
function closeDays(list) {
  const days = (us) => [...new Set(list.filter((h) => h.close_date && (h.market === "us" || isUs(h.stock_id)) === us).map((h) => String(h.close_date).slice(0, 10)))]
    .sort().map((d) => shortDay(d)).join("、");
  const tw = days(false), us = days(true);
  return tw && us && tw !== us ? `台股 ${tw}、美股 ${us}` : tw || us;
}

// NT$／US$ 金額：+12,345 這種寫法
function signedMoney(x, unit = "NT$") {
  if (x == null) return "—";
  const v = Math.round(x);
  return `${v > 0 ? "+" : v < 0 ? "−" : ""}${unit}${Math.abs(v).toLocaleString("zh-TW")}`;
}
function moneyIn(x, unit = "NT$") {
  if (x == null) return "—";
  return `${unit}${Math.round(x).toLocaleString("zh-TW")}`;
}

// 押了多少大盤：槓桿 ETF（代號 00 開頭、L 結尾，例如 00631L）算 2 倍，反向 ETF（R 結尾）算 −1 倍，其他算 1 倍。
// 今天頁和部位分析用同一個算法（獨立審查 e-5：以前兩頁算出不同答案）
function leverageOf(id) {
  const s = String(id || "").toUpperCase();
  if (/^00\d{3,4}L$/.test(s)) return 2;
  if (/^00\d{3,4}R$/.test(s)) return -1;
  return 1;
}
function marketExposure(list) {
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
const fmtMoney = (v) => (v == null ? "" : Math.round(v).toLocaleString("en-US"));
const parseMoney = (s) => {
  const x = Number(String(s || "").replace(/[,\s，元]/g, ""));
  return s === "" || Number.isNaN(x) ? null : x;
};

// ETF 成分透視（估算，後端 /api/etf-lookthrough）：rows＝[{ id, name, value }]（台股，市值），
// lt.etfs＝{ "0050": { leverage, holdings: [{ id, name, w }] }, ... }。個股直接算自己；有成分的 ETF 照權重 × 槓桿拆開；
// 讀不到成分的 ETF（例如主動式）列在 unknown。回傳金額由大到小，share＝占台股市值的比例（槓桿會讓加總超過 1）。
function lookThrough(rows, lt) {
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

const cleanNumber = (s) => String(s ?? "").normalize("NFKC").replace(/NT\$|US\$|[$,\s元股]/gi, "");

// 數字欄哪裡不對，一句話；沒問題或空白回 ""。以前是默默改掉（-5、0 變 1，1.5 變 2）
function numberProblem(text, { int = false, min = 0, max } = {}) {
  const s = String(text ?? "").trim();
  if (!s) return "";
  if (!/^-?(\d+\.?\d*|\.\d+)$/.test(s)) return "看不懂";
  const n = Number(s);
  if (int && !Number.isInteger(n)) return "要整數";
  if (n < min) return min > 0 ? `最少 ${min}` : "不能是負的";
  return max != null && n > max ? `最多 ${max.toLocaleString("zh-TW")}` : "";
}


const pct = (x, digits = 1) => {
  if (x == null) return "—";
  const s = (x * 100).toFixed(digits);
  return Number(s) === 0 ? `${(0).toFixed(digits)}%` : `${x > 0 ? "+" : ""}${s.replace("-", "−")}%`;
};
// 漲跌顏色：0 不上色
const sign = (x, digits = 1) => (x == null || Number((x * 100).toFixed(digits)) === 0 ? "zero" : x > 0 ? "pos" : "neg");
const money = (x) => (x == null ? "—" : Math.round(x).toLocaleString("zh-TW").replace("-", "−"));
const price = (x) => (x == null ? "—" : Number(x).toLocaleString("zh-TW", { maximumFractionDigits: 2 }));

// 三版持倉頁共用的假後端。規則照 src/twswing/web/ledger.py 和 api.py 的持倉那幾支寫，資料只在記憶體裡，重新整理就還原。
// 這裡的持股、股數、均價、股價全部是編的。
const TODAY = "2026-12-25";
const CLOSE_DAY = "2026-12-24";

// 查得到的股票：代號、名稱、（假的）收盤價。close 是 null＝還沒有收盤價
const STOCKS = [
  ["0056", "元大高股息", 40], ["00878", "國泰永續高股息", 25], ["006208", "富邦台50", 150], ["00713", "元大台灣高息低波", 55],
  ["00919", "群益台灣精選高息", 24.35], ["00679B", "元大美債20年", 28.4], ["00937B", "群益ESG投等債20+", 15.62],
  ["00757", "統一FANG+", 118.5], ["2330", "台積電", 1500], ["2317", "鴻海", 220], ["2412", "中華電", 128], ["2454", "聯發科", 1385],
  ["2881", "富邦金", 92.6], ["2603", "長榮", 201.5], ["3706", "神達", 88], ["2315", "神達", null], ["6806", "森崴能源", 96.3],
  ["2646", "星宇航空", null], ["QQQ", "Invesco QQQ Trust, Series 1", 620.4], ["VXUS", "Vanguard Total International Stock Index Fund ETF", 78.12],
  ["AAPL", "Apple Inc.", 270.5],
].map(([stock_id, name, close]) => ({ stock_id, name, close, close_date: close == null ? null : CLOSE_DAY }));

const KIND_NAME = { open: "原本登記", buy: "買進", transfer_in: "轉入", cost_adjust: "調整成本", match: "對帳", stock_dividend: "配股",
  split: "分割", cash_dividend: "配息", sell: "賣出" };
const ADDS = ["open", "buy", "transfer_in", "stock_dividend", "split"];

// h：[代號, 股數, 均價, 買進日, 停損價, 明細]
const E = (kind, date, x = {}) => ({ kind, date, shares: null, price: null, amount: null, ...x });
const NORMAL = [
  ["0056", 3000, 36.5, "2025-03-10", null, [E("open", "2025-03-10", { shares: 2000, price: 35 }), E("buy", "2026-05-06", { shares: 1000, price: 39.5 }),
    E("cash_dividend", "2026-07-21", { amount: 3210 }), E("cash_dividend", "2026-10-23", { amount: 2598 })]],
  ["00878", 2000, 21.8, "2025-08-01", null, []],
  ["2330", 50, 1580, "2026-11-12", 1400, []],
];
const SCENES = {
  normal: { name: "一般", rows: NORMAL, trades: [["2317", 500, 180, 212, "2026-01-15", "2026-11-30"], ["2603", 100, 215, 198.5, "2026-08-03", "2026-10-07"]] },
  warn: { name: "有提醒", rows: [
    ["2454", 200, 1460, "2026-09-02", 1400, []], // 碰到停損價
    ["0056", 3000, 36.5, "2025-03-10", null, NORMAL[0][5]],
    ["00878", 2500, null, "2026-12-01", null, [E("transfer_in", "2026-12-01", { shares: 2500 })]], // 轉入沒填均價
    ["2646", 1000, 28, "2026-12-22", null, []], // 沒有收盤價
  ], trades: [] },
  many: { name: "很多檔", rows: [
    ["2330", 1000, 1080, "2024-06-03", 1300, []], ["0056", 12000, 34.2, "2023-02-15", null, []], ["00878", 25000, 20.15, "2023-06-20", null, []],
    ["006208", 800, 112.4, "2025-01-08", null, []], ["00713", 5000, 51.3, "2025-05-19", null, []], ["00919", 18000, 23.9, "2024-11-04", null, []],
    ["00679B", 6000, 31.25, "2024-03-28", null, []], ["00937B", 10000, 16.05, "2025-10-02", null, []], ["2317", 1500, 178.5, "2025-07-14", 185, []],
    ["2412", 300, 124, "2026-02-26", null, []], ["2881", 2350, 71.8, "2025-04-11", null, []], ["2603", 37, 219, "2026-06-30", 190, []],
    ["QQQ", 12, 488.25, "2025-02-03", null, []], ["VXUS", 60, 64.9, "2025-02-03", null, []],
  ], trades: [["6806", 1000, 118, 97.4, "2026-01-20", "2026-12-18"], ["2454", 50, 1190, 1402, "2025-09-09", "2026-11-05"], ["AAPL", 5, 231.4, 268, "2025-06-10", "2026-10-28"]] },
  empty: { name: "還沒有持股", rows: [], trades: [] },
  error: { name: "讀不到", rows: NORMAL, trades: [], fail: 1 },
};

let db, seq;
const settings = { capital: 500000, capital_us: null, fee_discount: 0.6 };
const day = (d) => String(d || "").slice(0, 10);
const need = (ok, text) => { if (!ok) throw new Error(text); };

function load(scene = "normal") {
  const s = SCENES[scene] || SCENES.normal;
  seq = 1;
  settings.capital = 500000;
  db = { scene, failLeft: s.fail || 0, holdings: [], entries: [], trades: [] };
  for (const [stock_id, shares, cost, bought_on, stop, es] of s.rows) {
    const id = seq++;
    db.holdings.push({ id, stock_id, shares, cost, bought_on, stop });
    for (const e of es) db.entries.push({ ...e, id: seq++, holding_id: id });
    if (es.length) apply(id);
  }
  for (const [stock_id, shares, cost, px, bought_on, sold_on] of s.trades) db.trades.push(makeTrade({ stock_id, shares: 0, cost, bought_on, stop: null }, shares, px, sold_on));
}

// ledger.derive：照日期算出現在的股數、均價
function derive(entries) {
  let shares = 0, total = 0, known = true, divs = 0;
  const rows = [...entries].sort((a, b) => (a.kind !== "open") - (b.kind !== "open") || day(a.date).localeCompare(day(b.date)) || a.id - b.id).map((e) => {
    const n = Number(e.shares) || 0;
    if (ADDS.includes(e.kind)) {
      need(n > 0, `${KIND_NAME[e.kind]}的股數要大於 0`);
      if (["open", "buy", "transfer_in"].includes(e.kind)) { if (e.price == null) known = false; else total += n * e.price; }
      shares += n;
    } else if (e.kind === "sell") {
      need(n > 0 && n <= shares, `賣出的股數要在 1 到 ${shares} 之間`);
      total -= (shares ? total / shares : 0) * n; shares -= n;
    } else if (e.kind === "cost_adjust") {
      need(e.price != null && shares > 0, "調整成本要填每股成本");
      total = shares * e.price; known = true;
    } else if (e.kind === "match") {
      need(n > 0 && e.price != null, "對帳要填股數和均價");
      shares = n; total = n * e.price; known = true;
    } else if (e.kind === "cash_dividend") divs += Number(e.amount) || 0;
    return { ...e, after_shares: shares, after_cost: shares && known ? total / shares : null };
  });
  return { shares, cost: shares && known ? total / shares : null, cost_known: known, dividends: divs, rows };
}
const mine = (id) => db.entries.filter((e) => e.holding_id === id);
const find = (id) => { const h = db.holdings.find((x) => x.id === id); need(h, "這一檔已經不在持倉了"); return h; };
function apply(id) {
  const h = find(id), r = derive(mine(id));
  need(r.shares > 0, "明細算出來沒有股數了；全部賣掉請用「賣出」");
  h.shares = r.shares;
  h.cost = r.cost_known ? Math.round(r.cost * 1e4) / 1e4 : null; // 正式網站現在會留著舊均價，賺賠就錯了；選定之後後端要一起改
  return r;
}
// 改到一半出錯就整筆不存（後端的交易）
function tx(fn) { const was = JSON.stringify(db); try { return fn(); } catch (e) { db = JSON.parse(was); throw e; } }

const full = (h) => { const s = STOCKS.find((x) => x.stock_id === h.stock_id); return { ...h, name: s?.name || "", close: s?.close ?? null, close_date: s?.close_date ?? null, market: isUs(h.stock_id) ? "us" : "tw" }; };
function holdings() {
  if (db.failLeft > 0) { db.failLeft -= 1; throw new Error("連不上網站"); }
  return db.holdings.map(full);
}
const holding = (id) => full(find(id));
const byCode = (code) => { const h = db.holdings.find((x) => x.stock_id === String(code || "").toUpperCase()); return h ? full(h) : null; };
function entries(id) {
  const es = mine(id);
  if (!es.length) return { entries: [], summary: null };
  const r = derive(es);
  return { entries: r.rows, summary: { shares: r.shares, cost: r.cost, cost_known: r.cost_known, dividends: r.dividends } };
}

function add({ stock_id, shares, cost = null, bought_on = null }) {
  need(stock_id && shares > 0, "代號和股數要填");
  need(!byCode(stock_id), `${stock_id} 已經登記過了`);
  const h = { id: seq++, stock_id: String(stock_id).toUpperCase(), shares, cost, bought_on, stop: null };
  db.holdings.push(h);
  return full(h);
}
// kind：buy、transfer_in、cost_adjust、stock_dividend、split、cash_dividend
function addEntry(id, { kind, date, shares = null, price = null, amount = null }) {
  return tx(() => {
    const h = find(id);
    need(date, "日期要填");
    if (["buy", "transfer_in", "stock_dividend", "split"].includes(kind)) need(shares > 0, "股數要填");
    if (kind === "buy") need(price != null, "成交價要填");
    if (kind === "cash_dividend") need(amount > 0, "金額要填");
    if (!mine(id).length) db.entries.push({ ...E("open", [day(h.bought_on) || date, date].sort()[0], { shares: h.shares, price: h.cost }), id: seq++, holding_id: id });
    db.entries.push({ id: seq++, holding_id: id, kind, date, shares, price, amount });
    apply(id);
    return holding(id);
  });
}
// 改成和券商一樣：股數和均價。沒有明細直接改；有明細就在今天多記一筆，前面的不動
function match(id, { shares, cost = null, bought_on }) {
  return tx(() => {
    const h = find(id), es = mine(id);
    need(shares > 0, "股數要大於 0");
    if (!es.length) { h.shares = shares; h.cost = cost; if (bought_on !== undefined) h.bought_on = bought_on; return holding(id); }
    need(cost != null, "這一檔有明細，均價要填");
    const r = derive(es), last = r.rows.at(-1);
    const date = [TODAY, day(last.date)].sort().at(-1);
    const again = ["cost_adjust", "match"].includes(last.kind) && day(last.date) === date;
    const same = shares === r.shares;
    if (same && r.cost_known && Math.abs(r.cost - cost) < 5e-5) return holding(id);
    const v = same && !(again && last.kind === "match") ? { kind: "cost_adjust", shares: null, price: cost } : { kind: "match", shares, price: cost };
    if (again) Object.assign(db.entries.find((e) => e.id === last.id), v);
    else db.entries.push({ ...E(v.kind, date, v), id: seq++, holding_id: id });
    apply(id);
    return holding(id);
  });
}
function makeTrade(h, shares, px, sold_on) {
  const us = isUs(h.stock_id), d = settings.fee_discount, min = shares >= 1000 ? 20 : 1;
  const f = (v) => Math.max(min, v * FEE_RATE * d);
  const fees = us ? 0 : (h.cost ? f(h.cost * shares) : 0) + f(px * shares) + px * shares * taxRate(h.stock_id);
  const pnl = h.cost ? (px - h.cost) * shares - fees : null;
  return { id: seq++, stock_id: h.stock_id, name: STOCKS.find((s) => s.stock_id === h.stock_id)?.name || "", shares, cost: h.cost, price: px, bought_on: h.bought_on, sold_on,
    fees: Math.round(fees), pnl: pnl == null ? null : Math.round(pnl), stop: h.stop, market: us ? "us" : "tw" };
}
function sell(id, { shares, price: px, sold_on = TODAY }) {
  return tx(() => {
    const h = find(id);
    need(shares > 0, "賣了幾股要填");
    need(px > 0, "成交價要填");
    need(shares <= h.shares, `最多只有 ${h.shares} 股`);
    const t = makeTrade(h, shares, px, sold_on || TODAY);
    db.trades.unshift(t);
    let left = h.shares - shares;
    if (left) {
      h.shares = left;
      if (mine(id).length) { db.entries.push({ ...E("sell", t.sold_on, { shares, price: px }), id: seq++, holding_id: id, trade_id: t.id }); left = apply(id).shares; }
    } else { db.holdings = db.holdings.filter((x) => x.id !== id); db.entries = db.entries.filter((e) => e.holding_id !== id); }
    return { left, pnl: t.pnl, fees: t.fees, market: t.market, trade: t };
  });
}
const setStop = (id, stop) => { find(id).stop = stop ?? null; return holding(id); };
function remove(id) { find(id); db.holdings = db.holdings.filter((x) => x.id !== id); db.entries = db.entries.filter((e) => e.holding_id !== id); }
function editEntry(id, eid, v) {
  return tx(() => {
    const e = mine(id).find((x) => x.id === eid);
    need(e, "找不到這筆明細"); need(e.kind !== "sell", "賣出的明細要從「賣出紀錄」改");
    need(v.date, "日期要填");
    Object.assign(e, v);
    apply(id);
    return holding(id);
  });
}
function delEntry(id, eid) {
  return tx(() => {
    const e = mine(id).find((x) => x.id === eid);
    need(e, "找不到這筆明細"); need(e.kind !== "sell", "賣出的明細要從「賣出紀錄」刪");
    db.entries = db.entries.filter((x) => x.id !== eid);
    if (mine(id).length) apply(id);
    return holding(id);
  });
}
const trades = () => db.trades.map((t) => ({ ...t }));
// 刪掉記錯的賣出：股數放回持倉
function undoSale(tid) {
  return tx(() => {
    const t = db.trades.find((x) => x.id === tid);
    need(t, "找不到這筆賣出紀錄");
    const e = db.entries.find((x) => x.trade_id === tid);
    let h = e ? db.holdings.find((x) => x.id === e.holding_id) : db.holdings.find((x) => x.stock_id === t.stock_id);
    const before = h?.shares || 0;
    if (e) { db.entries = db.entries.filter((x) => x !== e); apply(h.id); }
    else if (h) { h.shares += t.shares; const o = db.entries.find((x) => x.holding_id === h.id && x.kind === "open"); if (o) { o.shares += t.shares; apply(h.id); } }
    else { h = { id: seq++, stock_id: t.stock_id, shares: t.shares, cost: t.cost, bought_on: t.bought_on, stop: t.stop }; db.holdings.push(h); }
    db.trades = db.trades.filter((x) => x.id !== tid);
    return { restored: h.shares - before, pnl: t.pnl, market: t.market };
  });
}
// 賺賠算進本金：回傳 { from, to }；沒設本金或沒有賺賠回 null（就不要問）
function pnlOffer({ pnl, market }, undo = false) {
  const cap = settings[market === "us" ? "capital_us" : "capital"];
  return cap > 0 && pnl ? { from: cap, to: Math.round(cap + (undo ? -pnl : pnl)) } : null;
}
const setCapital = (market, v) => { settings[market === "us" ? "capital_us" : "capital"] = v; };

// 先算給人看、不存：preview((HC) => HC.sell(id, {...})) → { ok, result, holding } 或 { ok: false, error }
function preview(fn, id) {
  const was = JSON.stringify(db), s = seq;
  try {
    const result = fn();
    const h = id != null ? db.holdings.find((x) => x.id === id) : null;
    return { ok: true, result, holding: h ? full(h) : null };
  } catch (e) { return { ok: false, error: e.message }; } finally { db = JSON.parse(was); seq = s; }
}

const norm = (s) => String(s ?? "").normalize("NFKC").trim().toUpperCase();
function search(q) {
  const t = norm(q);
  if (!t) return [];
  const hit = STOCKS.filter((s) => s.stock_id.startsWith(t) || norm(s.name).includes(t));
  return hit.sort((a, b) => (b.stock_id === t) - (a.stock_id === t) || (b.close != null) - (a.close != null)).slice(0, 8);
}
// 打的字 → 哪一檔；找不到回 null
function resolve(text) {
  const q = norm(text);
  const same = STOCKS.filter((s) => norm(s.name) === q);
  return STOCKS.find((s) => s.stock_id === q) || same.find((s) => s.close != null) || same[0] || null;
}
// 資料庫沒有、但寫法像代號的（剛上市）：回整理好的代號，不像回 ""
const codeLike = (text) => { const q = norm(text); return /^(\d{4,6}[A-Z]?|[A-Z]{1,5}([.-][A-Z]{1,2})?)$/.test(q) ? q.replace(".", "-") : ""; };

load("normal");
return { TODAY, CLOSE_DAY, STOCKS, SCENES, KIND_NAME, settings, load, holdings, holding, byCode, entries, add, addEntry, match, sell, setStop, remove, editEntry, delEntry, trades, undoSale, pnlOffer, setCapital, preview, search, resolve, codeLike, isUs, sharesText, sellCost, missingReason, stopHit, gapsText, closeDays, signedMoney, moneyIn, leverageOf, shortDay, parseDay, cleanNumber, numberProblem, money, price, pct, sign, FEE_RATE, taxRate,
  amounts: (h) => amounts(h, settings.fee_discount), totals: (list) => totals(list, settings.fee_discount) };
})();
