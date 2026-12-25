// 預覽用：把 /api 換成一起放上來的檔案。存東西一律不收，畫面會說明
(() => {
  const real = window.fetch.bind(window), cache = {};
  const J = (f) => (cache[f] ||= real(`./data/${f}.json`).then((r) => r.json()));
  const out = (s, d) => new Response(JSON.stringify(d), { status: s, headers: { "content-type": "application/json" } });
  let lists = null;
  window.fetch = async (u, o = {}) => {
    const s = typeof u === "string" ? u : u.url || String(u);
    if (!s.startsWith("/api")) return real(u, o);
    const url = new URL(s.slice(4), "https://x"), p = decodeURIComponent(url.pathname), m = (o.method || "GET").toUpperCase();
    const base = await J("base");
    if (m !== "GET") {
      if (p === "/watchlists") { lists = JSON.parse(o.body); return out(200, lists); }
      if (p === "/settings") return out(200, { ...base["/settings"].d, ...JSON.parse(o.body || "{}") });
      return out(400, { detail: "這是預覽版，記了不會存；正式網站照常能記" });
    }
    if (p === "/watchlists" && lists) return out(200, lists);
    if (p === "/stocks") {
      const q = (url.searchParams.get("q") || "").trim().toLowerCase(), k = url.searchParams.get("market");
      const us = (x) => /^[A-Za-z]/.test(x.stock_id);
      const rows = (await J("names")).filter((x) => (!k || us(x) === (k === "us")) && `${x.stock_id} ${x.name || ""} ${x.en || ""}`.toLowerCase().includes(q));
      const rank = (x) => (x.stock_id.toLowerCase() === q ? 0 : x.stock_id.toLowerCase().startsWith(q) ? 1 : 2);
      return out(200, rows.sort((a, b) => rank(a) - rank(b)).slice(0, 20));
    }
    if (p === "/holdings" && localStorage.getItem("noUs")) return out(200, base[p].d.filter((h) => h.market !== "us"));
    if (base[p]) return out(base[p].s, base[p].d);
    const i = (await J("index"))[p];
    if (i != null) { const x = (await J(`s${i}`))[p]; return out(x.s, x.d); }
    return out(404, { detail: "預覽版沒有放這一份資料" });
  };
})();
