// 預覽用：/api 換成一起放上來的假資料。資產頁可以試填，關掉就沒了；其他的存不了
(() => {
  const D = window.__DATA__, real = window.fetch.bind(window);
  const out = (s, d) => new Response(JSON.stringify(d), { status: s, headers: { "content-type": "application/json" } });
  window.fetch = async (u, o = {}) => {
    const s = typeof u === "string" ? u : u.url || String(u);
    if (!s.startsWith("/api")) return real(u, o);
    const p = decodeURIComponent(new URL(s.slice(4), "https://x").pathname), m = (o.method || "GET").toUpperCase();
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
    if (m !== "GET") return out(400, { detail: "這是預覽版，記了不會存" });
    return D[p] ? out(D[p].s, structuredClone(D[p].d)) : out(404, { detail: "預覽版沒有放這一份資料" });
  };
  const up = localStorage.getItem("try-rule"); // 截圖用：規則積極、剛換那天
  if (up) { const t = D["/today"].d; t.core.target = t.detail.etf_target = "00631L"; if (up !== "loan") D["/money"].d.loans = []; if (up === "flip") t.core.switches_30d = [{ date: t.date, to: "00631L" }]; }
  if (!location.hash || location.hash === "#/") location.hash = "#/money";
})();
