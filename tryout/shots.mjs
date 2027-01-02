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

const LOOK = `(() => { const w = document.documentElement.clientWidth, over = [], seen = (e) => e.getClientRects().length;
  for (const e of document.querySelectorAll('body *')) { const r = e.getBoundingClientRect(); if (!seen(e) || !r.width) continue; if (r.right > w + 1 || r.left < -1) over.push(e.tagName + '.' + e.className + ' ' + Math.round(r.left) + '~' + Math.round(r.right)); }
  const t = document.querySelector('.stbl'), c = t?.closest('.card'); const cut = t && c ? Math.round(t.getBoundingClientRect().right - (c.getBoundingClientRect().right - parseFloat(getComputedStyle(c).paddingRight))) : null;
  return { cut, sw: document.documentElement.scrollWidth, w, over: over.slice(0, 6), rows: [...document.querySelectorAll('.stbl tr')].map((r) => [...r.children].map((c) => c.innerText.trim().replace(/\\s+/g, ' '))), warn: [...document.querySelectorAll('.warn,.error')].filter(seen).map((e) => e.innerText.slice(0, 80)) }; })()`;
const tap = (x) => `(() => { const e = ${x}; if (!e) throw new Error('找不到'); e.click(); })()`;
const rep = {};
async function snap(P, name, w, h, mobile, tall = true) {
  const o = await P.ev(LOOK); rep[name] = o; if (o) { o.errs = P.errs.splice(0); o.reqs = P.reqs.splice(0); }
  const H = tall ? Math.max(h, await P.ev("Math.max(document.documentElement.scrollHeight, document.body.scrollHeight)")) : h;
  await P.cmd("Emulation.setDeviceMetricsOverride", { width: w, height: H, deviceScaleFactor: mobile ? 2 : 1, mobile }); await zz(500);
  const s = await P.cmd("Page.captureScreenshot", { format: "png" }); fs.writeFileSync(`${OUT}/${name}.png`, Buffer.from(s.data, "base64"));
  await P.cmd("Emulation.setDeviceMetricsOverride", { width: w, height: h, deviceScaleFactor: mobile ? 2 : 1, mobile }); await zz(200);
}
const put = (p, b) => fetch(`http://127.0.0.1:8102/api/us/paper${p}`, { method: "PUT", headers: { "content-type": "application/json" }, body: JSON.stringify(b) }).then((r) => r.status);
site(OLD, 8301, 8101); site(NEW, 8302, 8102);
async function visit(tag, port, w, h, m, q = "") {
  const P = await page();
  await P.cmd("Emulation.setDeviceMetricsOverride", { width: w, height: h, deviceScaleFactor: m ? 2 : 1, mobile: m }); await P.cmd("Emulation.setTouchEmulationEnabled", { enabled: m });
  const base = `http://127.0.0.1:${port}`;
  await P.cmd("Page.navigate", { url: base + "/icons/none.txt" }); await zz(200); await P.ev("localStorage.setItem('market','us'); localStorage.removeItem('us-span')");
  await P.cmd("Page.navigate", { url: base + "/paper" + q }); await zz(1500);
  if ((await P.ev("localStorage.getItem('market')")) !== "us" || !(await P.ev("!!document.querySelector('.uspaper')"))) { await P.ev("localStorage.setItem('market','us'); localStorage.removeItem('us-span')"); await P.cmd("Page.navigate", { url: base + "/paper" + (q || "?x=1") }); }
  for (let i = 0; i < 60; i++) { await zz(250); if (await P.ev("!!document.querySelector('.stbl')")) break; } await zz(900);
  await snap(P, `${w}-${tag}`, w, h, m); return P;
}
await (await visit("暖機", 8301, 390, 844, true)).close(); await zz(300);
const VW = [[390, 844, true], [320, 640, true], [1280, 860, false]];
const row = (n) => tap(`[...document.querySelectorAll('.stbl tbody tr')].find((r) => r.innerText.includes('${n}'))`);
for (const [w, h, m] of VW) {
  if (w !== 320) await (await visit("改前", 8301, w, h, m)).close();
  const P = await visit("改後-1從2008", 8302, w, h, m);
  const touch = async (fx, fy) => { const b = await P.ev("(() => { const e = document.querySelector('.cmp .lb svg'); e.scrollIntoView({ block: 'center' }); const r = e.getBoundingClientRect(); return [r.left, r.top, r.width, r.height]; })()"); const x = b[0] + b[2] * fx, y = b[1] + b[3] * fy;
    if (m) { await P.cmd("Input.dispatchTouchEvent", { type: "touchStart", touchPoints: [{ x, y }] }); await P.cmd("Input.dispatchTouchEvent", { type: "touchEnd", touchPoints: [] }); } else await P.cmd("Input.dispatchMouseEvent", { type: "mouseMoved", x, y }); await zz(400); };
  await touch(0.45, 0.5); await snap(P, `${w}-改後-2點圖中間`, w, h, m, false); await touch(0.9, 0.25); await snap(P, `${w}-改後-3點圖右上`, w, h, m, false);
  await P.ev("window.scrollTo(0, 0)"); await P.ev("document.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true }))");
  await P.ev(row("VIG 七成")); await zz(900); await snap(P, `${w}-改後-4點開一種`, w, h, m, false); await P.ev(tap("document.querySelector('.sheet header button')")); await zz(300);
  await P.ev(tap("[...document.querySelectorAll('.quick button')][1]")); await zz(2500); await snap(P, `${w}-改後-5從2022`, w, h, m);
  await P.ev(tap("[...document.querySelectorAll('.quick button')][2]")); await zz(2500); await snap(P, `${w}-改後-6從2026`, w, h, m);
  await P.ev(tap("document.querySelector('.top button')")); await zz(600); await snap(P, `${w}-改後-7改設定`, w, h, m); rep[`${w}-存著的`] = await fetch("http://127.0.0.1:8102/api/us/paper").then((r) => r.json()).then((x) => x.config); await P.close();
  await put("", { capital: 30000, start_on: "2026-01-02" });
}
fs.writeFileSync(`${OUT}/report.json`, JSON.stringify(rep, null, 1)); ch.kill(); process.exit(0);
