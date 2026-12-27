// 真的前端建置＋真的後端，用機器上原本就有的 Chrome 截圖。用法：node shots.mjs 改前dist 改後dist 輸出資料夾
import { spawn } from "node:child_process"; import fs from "node:fs"; import http from "node:http"; import path from "node:path";
const [, , OLD, NEW, OUT] = process.argv; fs.mkdirSync(OUT, { recursive: true });
const T = { ".html": "text/html; charset=utf-8", ".js": "text/javascript", ".css": "text/css", ".json": "application/json", ".png": "image/png", ".svg": "image/svg+xml", ".webmanifest": "application/json" };
const zz = (ms) => new Promise((r) => setTimeout(r, ms));
function site(root, port, back) { // 靜態檔＋把 /api 轉給後端（正式站是 Cloudflare 做這件事）
  http.createServer((q, r) => {
    if (q.url.startsWith("/api")) { const p = http.request({ host: "127.0.0.1", port: back, path: q.url, method: q.method, headers: q.headers }, (x) => { r.writeHead(x.statusCode, x.headers); x.pipe(r); }); p.on("error", () => { r.writeHead(502); r.end(); }); q.pipe(p); return; }
    let f = path.join(root, decodeURIComponent(q.url.split("?")[0])); if (!fs.existsSync(f) || fs.statSync(f).isDirectory()) f = path.join(root, "index.html");
    r.writeHead(200, { "content-type": T[path.extname(f)] || "text/plain" }); r.end(fs.readFileSync(f));
  }).listen(port);
}
const ch = spawn("google-chrome", ["--headless=new", "--remote-debugging-port=9333", "--no-first-run", "--user-data-dir=/tmp/chr", "--no-sandbox", "--hide-scrollbars", "--force-color-profile=srgb", "about:blank"], { stdio: "ignore" });
let ver; for (let i = 0; i < 60 && !ver; i++) { await zz(500); ver = await fetch("http://127.0.0.1:9333/json/version").then((r) => r.json()).catch(() => null); }
async function page() {
  const t = await fetch("http://127.0.0.1:9333/json/new?about:blank", { method: "PUT" }).then((r) => r.json());
  const ws = new WebSocket(t.webSocketDebuggerUrl); await new Promise((r) => (ws.onopen = r));
  let n = 0; const w = new Map(), P = { errs: [], reqs: [] };
  ws.onmessage = (m) => { const d = JSON.parse(m.data); if (d.id) { w.get(d.id)?.(d.result ?? d); return; }
    if (d.method === "Runtime.exceptionThrown") P.errs.push(d.params.exceptionDetails.exception?.description?.slice(0, 300) || d.params.exceptionDetails.text);
    if (d.method === "Runtime.consoleAPICalled" && ["error", "warning"].includes(d.params.type)) P.errs.push(d.params.args.map((a) => a.value || a.description).join(" ").slice(0, 300));
    if (d.method === "Log.entryAdded" && d.params.entry.level === "error") P.errs.push(`${d.params.entry.text} ${d.params.entry.url || ""}`.slice(0, 300));
    if (d.method === "Network.requestWillBeSent" && d.params.request.method !== "GET") P.reqs.push(`${d.params.request.method} ${new URL(d.params.request.url).pathname} ${d.params.request.postData || ""}`); };
  P.cmd = (method, params = {}) => new Promise((r) => { const id = ++n; w.set(id, r); ws.send(JSON.stringify({ id, method, params })); });
  P.ev = async (x) => { const r = await P.cmd("Runtime.evaluate", { expression: x, awaitPromise: true, returnByValue: true }); if (r.exceptionDetails) P.errs.push("測試程式：" + (r.exceptionDetails.exception?.description || "").slice(0, 200)); return r.result?.value; };
  for (const d of ["Page", "Runtime", "Log", "Network"]) await P.cmd(`${d}.enable`);
  P.close = () => fetch(`http://127.0.0.1:9333/json/close/${t.id}`).catch(() => {});
  return P;
}
// 超出畫面的、被切掉的字、圖有沒有真的畫出來、畫面上的字
const LOOK = `(() => { const w = document.documentElement.clientWidth, over = [], cut = [], seen = (e) => e.getClientRects().length;
  for (const e of document.querySelectorAll('body *')) { const r = e.getBoundingClientRect(); if (!seen(e) || !r.width) continue;
    if (r.right > w + 1 || r.left < -1) { let p = e.parentElement, ok = false; while (p && p !== document.body) { if (/auto|scroll/.test(getComputedStyle(p).overflowX)) { ok = true; break; } p = p.parentElement; } if (!ok) over.push(e.tagName + '.' + e.className + ' ' + Math.round(r.left) + '~' + Math.round(r.right)); }
    const s = getComputedStyle(e); if (/hidden|clip/.test(s.overflowX) && e.scrollWidth > e.clientWidth + 1 && e.innerText?.trim()) cut.push(e.className + ':' + e.innerText.slice(0, 40)); }
  const tbl = [...document.querySelectorAll('table')].filter(seen).map((t) => { const b = t.getBoundingClientRect(), c = t.closest('.card')?.getBoundingClientRect(); return c ? [Math.round(t.scrollWidth), Math.round(b.right - c.right)] : null; });
  const cv = [...document.querySelectorAll('.chart')].filter(seen).map((c) => [...c.querySelectorAll('canvas')].map((x) => { if (!x.width || !x.height) return 0; const g = x.getContext('2d').getImageData(0, 0, x.width, x.height).data; const s = new Set(); for (let i = 0; i < g.length; i += 4) if (g[i + 3]) s.add((g[i] >> 4) + ',' + (g[i + 1] >> 4) + ',' + (g[i + 2] >> 4)); return s.size; }));
  const cell = (r) => [...r.children].map((c) => c.innerText.trim().replace(/\\s+/g, ' '));
  return { sw: document.documentElement.scrollWidth, w, over: over.slice(0, 6), cut: cut.slice(0, 6), tbl, cv, status: [...document.querySelectorAll('.stbl tr')].filter(seen).map(cell), nums: [...document.querySelectorAll('.nums > div')].filter(seen).map(cell), log: [...document.querySelectorAll('.log tbody tr')].filter(seen).map(cell), how: [...document.querySelectorAll('.how li')].map((e) => e.innerText), cmp: [...document.querySelectorAll('.cmp tbody tr')].filter(seen).map(cell), on: [...document.querySelectorAll('.plans button.on')].filter(seen).map((b) => { const r = b.getBoundingClientRect(); return b.innerText.replace(/\\s+/g, ' ') + ' ' + Math.round(r.left) + '~' + Math.round(r.right); }), warn: [...document.querySelectorAll('.warn,.error,.banner')].filter(seen).map((e) => e.innerText.slice(0, 80)) }; })()`;
const tap = (x) => `(() => { const e = ${x}; if (!e) throw new Error('找不到要點的東西'); e.click(); return e.innerText?.slice(0, 40); })()`;
const row = (n) => tap(`[...document.querySelectorAll('.stbl tr')].find((r) => r.innerText.includes('${n}'))`);
const rep = {}; const VW = [["390", 390, 844, true], ["320", 320, 640, true], ["1280", 1280, 860, false]];
const cfg = JSON.parse(fs.readFileSync(process.env.PORTS)); // {名字: {back, old}}
let port = 8300;
async function open(P, base, url, w, h, mobile, market = "tw") {
  await P.cmd("Emulation.setDeviceMetricsOverride", { width: w, height: h, deviceScaleFactor: mobile ? 2 : 1, mobile }); await P.cmd("Emulation.setTouchEmulationEnabled", { enabled: mobile });
  await P.cmd("Page.navigate", { url: base + "/icons/none.txt" }); await zz(200); await P.ev(`localStorage.setItem('market','${market}')`);
  await P.cmd("Page.navigate", { url: base + url });
  for (let i = 0; i < 40; i++) { await zz(250); if (await P.ev("document.querySelector('main')?.innerText.trim().length > 40 && !document.querySelector('main .loading')")) break; } await zz(900);
}
async function snap(P, name, w, h, mobile) {
  const full = async () => { const H = Math.min(9000, await P.ev("Math.max(document.documentElement.scrollHeight, document.body.scrollHeight)")); await P.cmd("Emulation.setDeviceMetricsOverride", { width: w, height: H, deviceScaleFactor: mobile ? 2 : 1, mobile }); await zz(350); };
  const o = await P.ev(LOOK); rep[name] = o; if (o) { o.errs = P.errs.splice(0); o.reqs = P.reqs.splice(0); }
  await P.ev("window.scrollTo(0,0)"); await full(); const s = await P.cmd("Page.captureScreenshot", { format: "png" }); fs.writeFileSync(`${OUT}/${name}.png`, Buffer.from(s.data, "base64"));
  if (!name.startsWith("其他-") || name.endsWith("後")) { const q = await P.cmd("Page.captureScreenshot", { format: "webp", quality: 72 }); fs.mkdirSync(`${OUT}/w`, { recursive: true }); fs.writeFileSync(`${OUT}/w/${name}.webp`, Buffer.from(q.data, "base64")); }
  await P.cmd("Emulation.setDeviceMetricsOverride", { width: w, height: h, deviceScaleFactor: mobile ? 2 : 1, mobile }); await zz(150);
}
// 給使用者看的：只截那一塊，最上面直接標明是假資料
async function clip(P, name, sel, w, h, mobile) {
  await P.ev(`(() => { const e = document.querySelector('${sel}'), b = document.createElement('div'); b.id = 'fake'; b.textContent = '假資料示意：股票、價格、理由、新聞都是編的'; b.style.cssText = 'background:#b3261e;color:#fff;font-weight:700;font-size:15px;text-align:center;padding:8px 6px;margin:0 0 10px;border-radius:8px'; e.parentElement.insertBefore(b, e); window.scrollTo(0,0); })()`);
  await P.cmd("Emulation.setDeviceMetricsOverride", { width: w, height: Math.min(9000, await P.ev("document.documentElement.scrollHeight")), deviceScaleFactor: mobile ? 2 : 1, mobile }); await zz(400);
  const r = await P.ev(`(() => { const a = document.querySelector('#fake').getBoundingClientRect(), b = document.querySelector('${sel}').getBoundingClientRect(); return { x: Math.max(0, Math.min(a.left, b.left) - 8), y: a.top - 8, width: Math.max(a.width, b.width) + 16, height: b.bottom - a.top + 16 }; })()`);
  const q = await P.cmd("Page.captureScreenshot", { format: "webp", quality: 90, clip: { ...r, scale: 1 } }); fs.mkdirSync(`${OUT}/w`, { recursive: true }); fs.writeFileSync(`${OUT}/w/${name}.webp`, Buffer.from(q.data, "base64"));
  await P.ev("document.querySelector('#fake').remove()"); await P.cmd("Emulation.setDeviceMetricsOverride", { width: w, height: h, deviceScaleFactor: mobile ? 2 : 1, mobile }); await zz(150);
}
for (const [name, c] of Object.entries(cfg)) {
  const p = port++, base = `http://127.0.0.1:${p}`; site(c.old ? OLD : NEW, p, c.back);
  for (const [vn, w, h, m] of VW) {
    const P = await page(); await open(P, base, "/paper", w, h, m); await snap(P, `${vn}-${name}-1頁面`, w, h, m);
    if (c.old) { await P.ev(row("一半照")); await zz(700); await snap(P, `${vn}-${name}-2點一半`, w, h, m);
      for (const [n, q] of [["隔日沖", "3怎麼算"], ["投票版", "8投票版怎麼做"]]) { await P.ev(row(n)); await zz(900); await P.ev(`document.querySelector('.fold .how').open = true`); await zz(300); await snap(P, `${vn}-${name}-${q}`, w, h, m); } }
    else {
      if (name === "np") await P.ev(tap("document.querySelector('.fold > summary')")); else await P.ev(row("隔日沖"));
      await zz(900); await snap(P, `${vn}-${name}-2細節`, w, h, m);
      await P.ev(tap("document.querySelector('.fold .how summary')")); await zz(300); await snap(P, `${vn}-${name}-3怎麼算`, w, h, m);
      if (!["np", "wait0", "err500"].includes(name)) { await P.ev(row("投票版")); await zz(900); await snap(P, `${vn}-${name}-7投票版`, w, h, m); await P.ev(tap("document.querySelector('.fold .how summary')")); await zz(300); await snap(P, `${vn}-${name}-8投票版怎麼做`, w, h, m); }
      if (!["np", "wait0", "err500"].includes(name)) {
        await P.ev(row("AI 版")); await zz(900); await snap(P, `${vn}-${name}-9AI版`, w, h, m);
        if (name === "d60" && vn !== "320") await clip(P, `AI版-${vn}-1三版並排`, ".card.status", w, h, m), await clip(P, `AI版-${vn}-2AI版`, ".fold", w, h, m);
        await P.ev(`document.querySelectorAll('.fold .why').forEach((e, i) => (e.open = i < 3))`); await zz(300); if (name !== "wait") await snap(P, `${vn}-${name}-10點開理由`, w, h, m);
        if (name === "d60" && vn !== "320") await clip(P, `AI版-${vn}-3點開理由`, ".fold .log", w, h, m);
        await P.ev(`document.querySelector('.fold .how').open = true`); await zz(300); await snap(P, `${vn}-${name}-11AI版怎麼做`, w, h, m);
        if (name === "d60" && vn !== "320") await clip(P, `AI版-${vn}-4怎麼做`, ".fold .how", w, h, m);
      }
      if (name === "d60") { // 點別的帳戶、再點回來、按「看更早的」；只有點別的帳戶才會送出設定
        await P.ev(tap("[...document.querySelectorAll('.plans button')].find((b) => b.innerText.includes('全部照'))")); await zz(900); await snap(P, `${vn}-${name}-4換成全部跟規則`, w, h, m);
        await P.ev(tap("[...document.querySelectorAll('.plans button')].find((b) => b.innerText.includes('隔日沖'))")); await zz(900); await P.ev(tap("document.querySelector('.fold .more')")); await zz(300); await snap(P, `${vn}-${name}-5再點回隔日沖看更早`, w, h, m);
        await P.ev(tap("[...document.querySelectorAll('.plans button')].find((b) => b.innerText.includes('一半照'))")); await zz(900); await snap(P, `${vn}-${name}-6點回一半`, w, h, m);
      }
    }
    await P.close();
  }
}
// 其他頁：同一份資料，改前改後要一模一樣
const bo = `http://127.0.0.1:${port}`; site(OLD, port++, cfg.before.back); const bn = `http://127.0.0.1:${port}`; site(NEW, port++, cfg.d60.back); const cmp = {};
for (const [n, u, mk] of [["市場", "/", "tw"], ["今天", "/today", "tw"], ["持倉", "/holdings", "tw"], ["資產", "/money", "tw"], ["部位分析", "/exposure", "tw"], ["策略回測", "/details", "tw"], ["選股", "/screen", "tw"], ["個股", "/stock/9803", "tw"], ["美股市場", "/us", "us"], ["美股選股", "/us/screen", "us"], ["美股模擬", "/paper", "us"]])
  for (const [vn, w, h, m] of VW.slice(0, 1).concat(VW.slice(2))) { const r = [];
    for (const [k, b] of [["前", bo], ["後", bn]]) { const P = await page(); await open(P, b, u, w, h, m, mk); await snap(P, `其他-${vn}-${n}-${k}`, w, h, m); const o = rep[`其他-${vn}-${n}-${k}`]; r.push([await P.ev("document.querySelector('main').innerText"), fs.readFileSync(`${OUT}/其他-${vn}-${n}-${k}.png`), o.errs, await P.ev("location.pathname")]); await P.close(); }
    cmp[`${vn} ${n}`] = { path: r[1][3], 字一樣: r[0][0] === r[1][0], 圖一樣: r[0][1].equals(r[1][1]), 字數: r[1][0].length, 改前錯誤: r[0][2], 改後錯誤: r[1][2] }; }
fs.writeFileSync(`${OUT}/report.json`, JSON.stringify({ rep, cmp }, null, 1));
ch.kill(); process.exit(0);
