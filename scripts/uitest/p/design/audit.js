() => {
  const vis = (e) => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0 && getComputedStyle(e).visibility !== "hidden" && (!e.checkVisibility || e.checkVisibility()); };
  const own = (e) => [...e.childNodes].filter((n) => n.nodeType === 3).map((n) => n.textContent.trim()).join(" ").trim();
  const name = (e) => `${e.tagName.toLowerCase()}.${String(e.className?.baseVal ?? e.className).split(" ").filter((c) => !/^n-.*-/.test(c)).slice(0, 3).join(".")}`;
  const parse = (c) => { const m = c.match(/rgba?\(([^)]+)\)/); if (m) { const p = m[1].split(/[ ,/]+/).filter(Boolean).map(Number); return [p[0], p[1], p[2], p[3] ?? 1]; } const s = c.match(/color\(srgb ([^)]+)\)/); if (s) { const p = s[1].split(/[ /]+/).filter(Boolean).map(Number); return [p[0] * 255, p[1] * 255, p[2] * 255, p[3] ?? 1]; } return [0, 0, 0, 0]; };
  const over = (a, b) => [0, 1, 2].map((i) => a[i] * a[3] + b[i] * (1 - a[3])).concat(1);
  const bgOf = (e) => { const st = []; for (let x = e; x; x = x.parentElement) { const c = parse(getComputedStyle(x).backgroundColor); if (c[3] > 0) st.push(c); if (c[3] >= 1) break; } let b = [26, 29, 35, 1]; for (const c of st.reverse()) b = over(c, b); return b; };
  const lum = (c) => { const f = [0, 1, 2].map((i) => { const v = c[i] / 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; }); return 0.2126 * f[0] + 0.7152 * f[1] + 0.0722 * f[2]; };
  const op = (e) => { let o = 1; for (let x = e; x; x = x.parentElement) o *= +getComputedStyle(x).opacity; return o; };
  const all = [...document.querySelectorAll("main *, nav.tabs *, .n-dialog *")].filter(vis);
  const leaf = all.filter((e) => own(e) && !["SCRIPT", "STYLE"].includes(e.tagName));
  const low = {};
  for (const e of leaf) { const s = getComputedStyle(e); const bg = bgOf(e); let c = parse(e.namespaceURI?.includes("svg") ? s.fill : s.color); c = over([c[0], c[1], c[2], c[3] * op(e)], bg);
    const a = lum(c), b = lum(bg), r = (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05); if (r < 4.5) { const k = `${name(e)} ${r.toFixed(1)} ${s.fontSize}`; (low[k] ||= []).push(own(e).slice(0, 14)); } }
  const taps = {};
  for (const e of [...document.querySelectorAll("a, button, summary, [role=tab], .n-tabs-tab, .n-checkbox, input:not([type=checkbox]), th.sortable, .cal")].filter(vis)) {
    const box = e.tagName === "INPUT" ? e.closest(".n-input, .n-base-selection") || e : e; const r = box.getBoundingClientRect();
    if (r.height < 40) { const k = `${name(e)} h${Math.round(r.height)}`; (taps[k] ||= []).push((e.innerText || e.getAttribute("aria-label") || "").trim().replace(/\s+/g, " ").slice(0, 16) + "/w" + Math.round(r.width)); } }
  const cut = all.filter((e) => { const s = getComputedStyle(e); return /hidden|clip/.test(s.overflowX) && e.scrollWidth > e.clientWidth + 1 && (e.innerText || "").trim() && !/tabs/.test(e.className) && e.tagName !== "MAIN"; }).map((e) => `${name(e)} ${(e.innerText || "").trim().replace(/\s+/g, " ").slice(0, 40)} (${e.scrollWidth}>${e.clientWidth})`).slice(0, 15);
  const range = document.createRange();
  const rects = []; for (const e of leaf.slice(0, 1200)) for (const n of e.childNodes) if (n.nodeType === 3 && n.textContent.trim()) { range.selectNodeContents(n); for (const r of range.getClientRects()) if (r.width > 1) rects.push([r, e, n.textContent.trim().slice(0, 16)]); }
  const fixed = (e) => { for (let x = e; x; x = x.parentElement) if (/fixed|sticky|absolute/.test(getComputedStyle(x).position)) return true; return false; };
  const lap = []; const rr = rects.filter((x) => !fixed(x[1]));
  for (let i = 0; i < rr.length && lap.length < 12; i++) for (let j = i + 1; j < Math.min(rr.length, i + 60); j++) { const a = rr[i][0], b = rr[j][0]; if (rr[i][1] === rr[j][1]) continue; const w = Math.min(a.right, b.right) - Math.max(a.left, b.left), h = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top); if (w > 3 && h > 6) lap.push(`${rr[i][2]} × ${rr[j][2]} ${Math.round(w)}x${Math.round(h)}`); }
  const long = []; for (const e of leaf) { const s = getComputedStyle(e), fs = parseFloat(s.fontSize); range.selectNodeContents(e); const w = Math.max(0, ...[...range.getClientRects()].map((r) => r.width)); if (w / fs > 48) long.push(`${name(e)} ${Math.round(w / fs)}字寬 ${own(e).slice(0, 24)}`); }
  const scrolls = all.filter((e) => /auto|scroll/.test(getComputedStyle(e).overflowX) && e.scrollWidth > e.clientWidth + 2).map((e) => { const t = e.querySelector("tbody tr"); const td = t && [...t.children].slice(0, 3).map((x) => getComputedStyle(x).position); return `${name(e)} ${e.scrollWidth}>${e.clientWidth} ${td ? "欄 " + td.join(",") : ""} mask=${getComputedStyle(e).maskImage !== "none"} 標題=${(e.closest(".card")?.querySelector("h3")?.innerText || "").slice(0, 20)}`; });
  const notes = leaf.filter((e) => { const s = getComputedStyle(e); return parseFloat(s.fontSize) <= 14 && own(e).length >= 12 && !e.closest("table, svg, button"); }).map((e) => (e.closest("p, li, dd, .d, .muted") || e)).filter((e, i, a) => a.indexOf(e) === i).map((e) => `${getComputedStyle(e).fontSize} ${(e.innerText || "").replace(/\s+/g, " ").trim()}`);
  const box = (s) => { const e = document.querySelector(s); if (!e) return null; const r = e.getBoundingClientRect(), c = getComputedStyle(e); return { x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.width), h: Math.round(r.height), fs: c.fontSize, fw: c.fontWeight, m: c.margin }; };
  const h = [...document.querySelectorAll("main h1, main h2, main h3, main summary")].filter(vis).map((e) => { const s = getComputedStyle(e); return `${e.tagName} ${s.fontSize}/${s.fontWeight} ${(e.innerText || "").replace(/\s+/g, " ").slice(0, 26)}`; });
  return { height: document.documentElement.scrollHeight, hscroll: document.documentElement.scrollWidth - innerWidth, chars: document.querySelector("main")?.innerText.length, h1: box("main h1"), firstCard: box("main .card"), tabs: box(".n-tabs, .metabs"), low, taps, cut, lap, long: [...new Set(long)].slice(0, 25), scrolls, notes, h };
}
