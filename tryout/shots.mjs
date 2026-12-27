// 用 GitHub 機器上原本就有的 Chrome 截圖，順便看有沒有錯誤、有沒有東西超出畫面
import { spawn } from "node:child_process"; import fs from "node:fs"; import http from "node:http"; import path from "node:path";
const only = process.argv[2], off = ["phone", "small", "desktop"].indexOf(only), PORT = 8123 + off, DBG = 9333 + off;
const root = path.resolve("out/site"), T = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".json": "application/json" };
http.createServer((q, r) => { const f = path.join(root, decodeURIComponent(q.url.split("?")[0]).replace(/\/$/, "/index.html")); fs.readFile(f, (e, b) => { if (e) { r.writeHead(404); r.end(); } else { r.writeHead(200, { "content-type": T[path.extname(f)] || "text/plain" }); r.end(b); } }); }).listen(PORT);
const ch = spawn("google-chrome", ["--headless=new", "--remote-debugging-port=" + DBG, "--no-first-run", "--user-data-dir=/tmp/chr" + off, "--no-sandbox", "--force-color-profile=srgb", "about:blank"], { stdio: "ignore" });
const zz = (ms) => new Promise((r) => setTimeout(r, ms));
let tabs; for (let i = 0; i < 60 && !tabs; i++) { await zz(500); tabs = await fetch(`http://127.0.0.1:${DBG}/json`).then((r) => r.json()).catch(() => null); }
const ws = new WebSocket(tabs.find((t) => t.type === "page").webSocketDebuggerUrl); await new Promise((r) => (ws.onopen = r));
let n = 0; const wait = new Map(), errs = []; let where = "";
ws.onmessage = (m) => { const d = JSON.parse(m.data); if (d.id) { wait.get(d.id)?.(d.result ?? d); return; }
  if (d.method === "Runtime.exceptionThrown") errs.push([where, d.params.exceptionDetails.exception?.description?.slice(0, 300) || d.params.exceptionDetails.text]);
  if (d.method === "Runtime.consoleAPICalled" && ["error", "warning"].includes(d.params.type)) errs.push([where, d.params.args.map((a) => a.value || a.description).join(" ").slice(0, 300)]); };
const cmd = (method, params = {}) => new Promise((r) => { const id = ++n; wait.set(id, r); ws.send(JSON.stringify({ id, method, params })); });
const ev = async (x) => (await cmd("Runtime.evaluate", { expression: x, awaitPromise: true, returnByValue: true })).result?.value;
await cmd("Page.enable"); await cmd("Runtime.enable"); fs.mkdirSync("out/shots", { recursive: true });
const OVER = `(() => {
const COUNT = () => { const probe = document.createElement('i'); probe.style.color = 'var(--muted)'; document.body.append(probe); const muted = getComputedStyle(probe).color; probe.remove();
  const root = document.querySelector('.sheet') || document.querySelector('main'), gray = [], heads = [];
  for (const e of root.querySelectorAll('*')) { if (!e.getClientRects().length || e.closest('nav,.mktbar')) continue; if (/^(H1|H2|H3|H4|LEGEND)$/.test(e.tagName) && !e.classList.contains('hide')) heads.push(e.innerText.trim());
    if (getComputedStyle(e).color !== muted || (e.parentElement && getComputedStyle(e.parentElement).color === muted && e.parentElement !== root)) continue; const t = e.innerText?.trim(); if (t && t.replace(/[^\\u4e00-\\u9fff]/g, '').length >= 8) gray.push(t.replace(/\\s+/g, ' ')); }
  return { gray, heads }; }; const w = document.documentElement.clientWidth, o = []; for (const e of document.querySelectorAll('main *')) { const r = e.getBoundingClientRect(); if (r.width && r.right > w + 1) { let p = e.parentElement, ok = false; while (p) { const s = getComputedStyle(p); if (/auto|scroll|hidden|clip/.test(s.overflowX)) { ok = true; break; } p = p.parentElement; } if (!ok) o.push(e.tagName + '.' + e.className + ' ' + Math.round(r.right)); } } return { sw: document.documentElement.scrollWidth, w, o: o.slice(0, 5), text: document.querySelector('main')?.innerText.length, ...COUNT(), err: [...document.querySelectorAll('.error')].map((e) => e.innerText.slice(0, 80)) }; })()`;
const pages = JSON.parse(fs.readFileSync("tryout/pages.json")), report = [];
for (const [dev, w, h, mobile] of [["phone", 390, 844, true], ["small", 320, 640, true], ["desktop", 1280, 860, false]].filter((x) => x[0] === only)) {
  await cmd("Emulation.setDeviceMetricsOverride", { width: w, height: h, deviceScaleFactor: mobile ? 2 : 1.5, mobile });
  await cmd("Emulation.setTouchEmulationEnabled", { enabled: mobile });
  const FAKE = JSON.parse(fs.readFileSync('out/base.json')).TRY.fake;
  for (const [name, m, url0, js, flag] of pages) { const url = url0.replace('FAKE', FAKE);
    where = `${dev}/${name}`;
    await cmd("Page.navigate", { url: "about:blank" }); await zz(50);
    await cmd("Page.navigate", { url: `http://127.0.0.1:${PORT}/#/` }); await zz(150);
    await ev(`localStorage.clear();localStorage.setItem('market','${m}');localStorage.setItem('try','${flag || ''}')`);
    await cmd("Page.navigate", { url: "about:blank" }); await zz(50);
    await cmd("Page.navigate", { url: `http://127.0.0.1:${PORT}/#${url}` }); await zz(1600);
    if (js) { const r = await ev(`(async()=>{${js}})()`); if (r) report.push([where, "js", r]); await zz(700); }
    const o = await ev(OVER); report.push([where, o]);
    const s = await cmd("Page.captureScreenshot", { format: "png" }); fs.writeFileSync(`out/shots/${dev}-${name}.png`, Buffer.from(s.data, "base64"));
    if (dev !== "small") { const H = Math.min(7000, await ev("document.documentElement.scrollHeight")); await cmd("Emulation.setDeviceMetricsOverride", { width: w, height: H, deviceScaleFactor: 1, mobile }); await zz(250);
      const f = await cmd("Page.captureScreenshot", { format: "png" }); fs.writeFileSync(`out/shots/${dev}-${name}-full.png`, Buffer.from(f.data, "base64"));
      await cmd("Emulation.setDeviceMetricsOverride", { width: w, height: h, deviceScaleFactor: mobile ? 2 : 1.5, mobile }); }
  }
}
fs.writeFileSync(`out/report-${only}.json`, JSON.stringify({ report, errs }, null, 1));
console.log("errs", errs.length, JSON.stringify(errs.slice(0, 12)));
for (const [w0, o, x] of report) if (x || o.sw > o.w || o.o?.length || o.err?.length || !(o.text > 50)) console.log(w0, JSON.stringify(x || { ...o, gray: o.gray?.length, heads: o.heads?.length }));
ch.kill(); process.exit(0);
