// 假的網站（hc-uiholdings 幾個測試共用）：srv 是網站上存的；mode.lost＝寫入做了、但回應丟掉；mode.fail＝那個請求真的沒做到；mode.still＝記了賣出、股數不變（後來照券商改過）
const store = new Map();
globalThis.localStorage = { getItem: (k) => (store.has(k) ? store.get(k) : null), setItem: (k, v) => store.set(k, String(v)), removeItem: (k) => store.delete(k) };
globalThis.window = new EventTarget();
globalThis.window.location = { reload() {} };

export const srv = { settings: { capital: 800000, capital_us: null, fee_discount: 0.6, plan: "half" }, holdings: [], trades: [], entries: [] };
export const mode = { lost: null, fail: null, still: false };
let calls = [];
const json = (x, status = 200) => new Response(JSON.stringify(x), { status, headers: { "content-type": "application/json" } });
const bad = () => new Response("<h1>502</h1>", { status: 502 });
function handle(m, p, b) {
  const id = Number(p.split("/")[2]);
  if (p === "/settings") { if (m === "PUT") Object.assign(srv.settings, b); return { ...srv.settings, _stored: Object.keys(srv.settings) }; }
  if (p === "/holdings" && m === "POST") { const x = { id: 100 + srv.holdings.length, ...b }; srv.holdings.push(x); return { id: x.id }; }
  if (p === "/holdings") return srv.holdings;
  if (p === "/trades") return srv.trades;
  if (m === "DELETE" && p.startsWith("/trades/")) { const t = srv.trades.find((x) => x.id === id); srv.trades = srv.trades.filter((x) => x !== t); return { ok: true, pnl: t.pnl, restored: t.shares }; }
  if (/entries\/\d+$/.test(p)) {
    const eid = Number(p.split("/").at(-1));
    if (m === "DELETE") srv.entries = srv.entries.filter((e) => e.id !== eid); else { const e = Object.assign(srv.entries.find((x) => x.id === eid), b); if (e.kind === "buy" && e.fee == null) e.fee = 99; } // 和真的網站一樣：沒給手續費就自己估
  }
  if (m === "POST" && /entries$/.test(p)) {
    if (!srv.entries.length) srv.entries.push({ id: 1, kind: "open", date: "2025-01-02", shares: srv.holdings[0].shares, price: srv.holdings[0].cost });
    srv.entries.push({ id: Math.max(...srv.entries.map((e) => e.id)) + 1, ...b });
  }
  if (/entries/.test(p)) return { entries: srv.entries, summary: null };
  const h = srv.holdings.find((x) => x.id === id);
  if (m === "DELETE") { srv.holdings = srv.holdings.filter((x) => x !== h); return { ok: true }; }
  if (p.endsWith("/sell")) {
    const t = { id: 50 + srv.trades.length, stock_id: h.stock_id, shares: b.shares, price: b.price, sold_on: b.sold_on, cost: h.cost, fees: 10, pnl: (b.price - h.cost) * b.shares - 10, market: "tw" };
    srv.trades.unshift(t);
    if (!mode.still) h.shares -= b.shares;
    if (!h.shares) srv.holdings = srv.holdings.filter((x) => x !== h);
    return { ok: true, left: h.shares, fees: t.fees, pnl: t.pnl, market: "tw" };
  }
  Object.assign(h, b);
  return p.endsWith("/match") ? { entries: srv.entries, summary: null } : { ok: true };
}
globalThis.fetch = async (url, { method = "GET", body } = {}) => {
  const p = String(url).replace(/^\/api/, "").replace(/[?&]t=\d+$/, "");
  calls.push(`${method} ${p}`);
  if (mode.fail?.test(`${method} ${p}`)) return bad();
  const r = structuredClone(handle(method, p, body && JSON.parse(body)));
  return mode.lost?.test(`${method} ${p}`) ? bad() : json(r);
};
export const wrote = () => calls.filter((c) => !c.startsWith("GET"));
export const reset = (x = {}) => { Object.assign(mode, { lost: null, fail: null, still: false }, x); calls = []; };
