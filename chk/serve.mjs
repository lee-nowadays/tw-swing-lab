import http from "node:http"; import { build, start, BASE } from "../mcp/test/local-worker.js";
import { fileURLToPath } from "node:url";
const w = await start({ script: await build(undefined, { file: fileURLToPath(new URL(`../mcp/src/${process.env.V}.js`, import.meta.url)) }) });
// 瀏覽器連這裡，轉給 Worker；送出密碼的那次故意慢一秒，像真的網路
http.createServer(async (q, r) => {
  const b = []; for await (const x of q) b.push(x);
  if (q.url === "/expire") { const kv = await w.kv(); for (const k of (await kv.list({ prefix: "transaction:" })).keys) await kv.delete(k.name); r.end("ok"); return; }
  if (q.url === "/grants") { r.end(String((await w.grants()).length)); return; }
  const a = await w.f(q.url, { method: q.method, headers: Object.fromEntries(Object.entries(q.headers).filter(([k]) => ["cookie", "content-type"].includes(k))), body: q.method === "GET" ? undefined : Buffer.concat(b).toString() });
  const t = await a.text(); if (q.method === "POST" && q.url.startsWith("/authorize")) await new Promise((z) => setTimeout(z, 1000));
  const h = { "content-type": a.headers.get("content-type") || "text/plain" }; if (a.headers.get("location")) h.location = a.headers.get("location").replace("https://client.example", BASE); 
  const c = a.headers.getSetCookie(); if (c.length) h["set-cookie"] = c;
  r.writeHead(a.status, h); r.end(t);
}).listen(18937, () => console.log("up"));
