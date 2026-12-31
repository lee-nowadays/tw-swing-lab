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
  return { sw: document.documentElement.scrollWidth, w, over: over.slice(0, 6), rows: [...document.querySelectorAll('.stbl tr')].map((r) => [...r.children].map((c) => c.innerText.trim().replace(/\\s+/g, ' '))), warn: [...document.querySelectorAll('.warn,.error')].filter(seen).map((e) => e.innerText.slice(0, 80)) }; })()`;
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
  await P.cmd("Page.navigate", { url: base + "/icons/none.txt" }); await zz(200); await P.ev("localStorage.setItem('market','us')");
  await P.cmd("Page.navigate", { url: base + "/paper" + q }); await zz(1500);
  if ((await P.ev("localStorage.getItem('market')")) !== "us" || !(await P.ev("!!document.querySelector('.uspaper')"))) { await P.ev("localStorage.setItem('market','us')"); await P.cmd("Page.navigate", { url: base + "/paper" + (q || "?x=1") }); }
  for (let i = 0; i < 60; i++) { await zz(250); if (await P.ev("!!document.querySelector('.stbl')")) break; } await zz(900);
  await snap(P, `${w}-${tag}`, w, h, m); return P;
}
await (await visit("暖機", 8301, 390, 844, true)).close(); await zz(300);
const VW = [[390, 844, true], [320, 640, true], [1280, 860, false]];
const row = (n) => tap(`[...document.querySelectorAll('.stbl tbody tr')].find((r) => r.innerText.includes('${n}'))`);
for (const [w, h, m] of VW) {
  if (w !== 320) await (await visit("改前", 8301, w, h, m)).close();
  const P = await visit("改後-1今年", 8302, w, h, m);
  await P.ev(row("自己配")); await zz(700); await snap(P, `${w}-改後-2填比例`, w, h, m, false);
  for (let i = 0; i < 10; i++) if (await P.ev("!document.querySelectorAll('.mix .step')[0].disabled")) await P.ev(tap("document.querySelectorAll('.mix .step')[0]"));
  for (let i = 0; i < 6; i++) await P.ev(tap("document.querySelectorAll('.mix .step')[1]")); await zz(200); await snap(P, `${w}-改後-3還差`, w, h, m, false);
  for (let i = 0; i < 4; i++) await P.ev(tap("document.querySelectorAll('.mix .step')[3]")); await zz(200);
  await P.ev(tap("document.querySelector('.mix button[type=submit]')")); await zz(1500); await snap(P, `${w}-改後-4自己配好`, w, h, m);
  await P.ev(tap("[...document.querySelectorAll('.quick button')].at(-1)")); await zz(2500); await snap(P, `${w}-改後-5從2008`, w, h, m);
  await P.ev(row("QQQ 三成")); await zz(700); await snap(P, `${w}-改後-6點開一種`, w, h, m, false); await P.ev(tap("document.querySelector('.sheet header button')")); await zz(300);
  await P.ev(tap("[...document.querySelectorAll('.quick button')][1]")); await zz(2500); await snap(P, `${w}-改後-7近5年`, w, h, m);
  await P.ev(tap("[...document.querySelectorAll('.top button')].at(-1)")); await zz(600); await snap(P, `${w}-改後-8改設定`, w, h, m); await P.close();
  if (w === 390) await (await visit("改後-9全部", 8302, w, h, m, "?all=1")).close();
  await put("", { capital: 30000, start_on: "2026-01-02" });
  await put("/mix", { weights: { VT: 100 } });
}
fs.writeFileSync(`${OUT}/report.json`, JSON.stringify(rep, null, 1)); ch.kill(); process.exit(0);
