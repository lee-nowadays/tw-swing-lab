// 預覽用：/api 換成一起放上來的假資料。資產頁可以試填，關掉就沒了；其他的存不了
(() => {
  const D = window.__DATA__, real = window.fetch.bind(window), TRY = D.TRY;
  const out = (s, d) => new Response(JSON.stringify(d), { status: s, headers: { "content-type": "application/json" } });
  let waiting = null, US = false;
  const flags = (localStorage.getItem("try") || "").split(","); // 截圖用
  if (flags.includes("us")) US = true; // 截圖用
  if (flags.includes("voice")) waiting = TRY.voice.waiting; // 截圖用
  if (flags.includes("ask")) D["/money"].d.unsettled = { day: "2026-12-26", stocks: ["0050"], upto: "2026-12-26T03:00:00.000000+00:00", due: "2026-12-29" }; // 截圖用
  if (flags.includes("old")) for (const k of ["cash", "loans"]) D["/money"].d[k].forEach((x) => { x.on = "2026-11-20"; }); // 截圖用
  if (flags.includes("empty")) { D["/money"].d.cash = D["/money"].d.loans = null; D["/money/log"].d.days = []; } // 截圖用
  if (flags.includes("us")) for (const x of D["/money/log"].d.days) { x.us = 160000; x.exposure += 160000; } // 截圖用
  if (flags.includes("one")) D["/money/log"].d.days = []; // 截圖用
  if (flags.includes("none")) D["/holdings"].d = []; // 截圖用
  if (flags.includes("flip")) for (const [k, v] of Object.entries(TRY.flip)) D[k].d = v; // 截圖用
  if (flags.includes("fwd")) D["/forward"].d = TRY.fwd; // 截圖用
  if (flags.includes("uspaper")) D["/us/paper"] = { s: 200, d: TRY.uspaper }; // 截圖用
  if (flags.includes("stop")) D["/holdings"].d[0].stop = D["/holdings"].d[0].close + 3; // 截圖用
  if (flags.includes("stale")) { D["/today"].d.stale = true; D["/today"].d.expected = "2026-12-29"; D["/freshness"].d.expected = "2026-12-29"; D["/freshness"].d.stale = true; } // 截圖用
  if (flags.includes("ok")) { D["/holdings"].d = D["/holdings"].d.filter((h) => h.stock_id !== "00631L"); D["/money"].d.loans = []; } // 截圖用
  if (flags.includes("etf")) { // 截圖用：只有 ETF，成分是編的
    D["/holdings"].d = D["/holdings"].d.filter((h) => /^00/.test(h.stock_id));
    const w = [.42, .06, .05, .04, .03, ...Array(45).fill(.4 / 45)], holdings = w.map((x, i) => ({ id: String(1201 + i), name: `假公司${i + 1}`, w: x }));
    D["/etf-lookthrough"].d = { at: "2026-12-28T11:00:00+00:00", date: "2026-12-28", method: "estimate_market_cap", top_n: 50, etfs: { "0050": { leverage: 1, holdings }, "00631L": { leverage: 2, holdings } } };
  }
  window.fetch = async (u, o = {}) => {
    const s = typeof u === "string" ? u : u.url || String(u);
    if (!s.startsWith("/api")) return real(u, o);
    const url = new URL(s.slice(4), "https://x"), p = decodeURIComponent(url.pathname), m = (o.method || "GET").toUpperCase();
    if (m === "PUT" && p === "/money") {
      const b = JSON.parse(o.body), x = D["/money"].d;
      if (b.rev !== x.rev) return out(409, { detail: "別台裝置剛改過這一頁，這次沒有存。最新的已經讀進來，看一下再按一次存" });
      D["/money"].d = { ...x, cash: b.cash, loans: b.loans, lines: b.lines, rev: x.rev + 1, unsettled: b.settled ? null : x.unsettled };
      return out(200, D["/money"].d);
    }
    if (m === "POST" && p === "/money/settled") { D["/money"].d.unsettled = null; return out(200, D["/money"].d); }
    const L = D["/money/log"].d;
    if (m === "PUT" && p === "/money/log") { const day = new Date(Date.now() + 288e5).toISOString().slice(0, 10); L.days = [...L.days.filter((x) => x.day !== day), { day, ...JSON.parse(o.body) }].sort((a, b) => (a.day < b.day ? -1 : 1)); return out(200, L); }
    if (m === "DELETE" && p.startsWith("/money/log/")) { L.days = L.days.filter((x) => x.day !== p.slice(11)); return out(200, L); }
    if (m === "PUT" && p === "/settings") return out(200, { ...D["/settings"].d, ...JSON.parse(o.body || "{}") });
    if (m === "PUT" && p === "/watchlists") { D[p].d = JSON.parse(o.body); return out(200, D[p].d); }
    if (p === "/paper" && m === "PUT") return out(200, {});
    if (p === "/voice/waiting") return out(200, { waiting });
    if (p === "/voice/drop") { waiting = null; return out(200, {}); }
    if (m !== "GET") return out(400, { detail: "這是預覽版，記了不會存" });
    if (p === "/stocks") {
      const q = (url.searchParams.get("q") || "").trim().toLowerCase(), all = [...new Map(D["/holdings"].d.map((h) => [h.stock_id, { stock_id: h.stock_id, name: h.name, close: h.close }])).values()];
      return out(200, all.filter((x) => `${x.stock_id} ${x.name || ""}`.toLowerCase().includes(q)));
    }
    if (p === "/holdings" && !US) return out(200, D[p].d.filter((h) => h.market !== "us" && !/^[A-Za-z]/.test(h.stock_id)));
    return D[p] ? out(D[p].s, structuredClone(D[p].d)) : out(404, { detail: "預覽版沒有放這一份資料" });
  };
  if (!location.hash) location.hash = "#/money";
})();
