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
