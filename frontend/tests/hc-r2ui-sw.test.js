// service worker：收到一半斷線，要退回上次存的；換規則時不要把存好的網頁一起丟掉
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import vm from "node:vm";

const src = readFileSync(new URL("../public/sw.js", import.meta.url), "utf-8");
const ORIGIN = "https://site.test";
const cut = () => new ReadableStream({ start(c) { c.enqueue(new TextEncoder().encode('[{"shares":')); }, pull(c) { c.error(new TypeError("network error")); } });
function boot() {
  const on = {}, dropped = [];
  let names = [];
  const cache = { put: async (_, r) => { await r.arrayBuffer(); }, keys: async () => [], delete: async () => true };
  const caches = { open: async () => cache, keys: async () => names, delete: async (k) => dropped.push(k),
    match: async (r, { cacheName }) => (cacheName.includes("api") ? Response.json([{ shares: 2000 }]) : cacheName.includes("pages") ? new Response("<html>old") : undefined) };
  const fetch = async (r) => Object.defineProperty(new Response(cut(), { headers: { "content-type": new URL(r.url).pathname.startsWith("/api/") ? "application/json" : "text/html" } }), "type", { value: "basic" });
  const self = { addEventListener: (k, f) => { on[k] = f; }, location: { origin: ORIGIN }, skipWaiting() {}, clients: { claim: async () => {} } };
  vm.runInNewContext(src, { self, caches, fetch, URL, Response, Headers });
  return {
    get: (path, mode = "cors") => new Promise((ok, no) => on.fetch({ request: { url: ORIGIN + path, method: "GET", mode }, respondWith: (p) => Promise.resolve(p).then(ok, no) })),
    async activate(have) { names = have; let p; on.activate({ waitUntil: (x) => { p = x; } }); await p; return dropped; },
  };
}

test("收到一半斷線：資料和網頁都退回上次存的，資料標成離線", async () => {
  const { get } = boot();
  const r = await get("/api/screener");
  assert.equal(r.headers.get("x-offline"), "1");
  assert.equal((await r.json())[0].shares, 2000);
  assert.equal(await (await get("/holdings", "navigate")).text(), "<html>old");
});

test("從線上那版換過來：舊的 /api 清掉，網頁和程式留著，換版後馬上離線也打得開", async () => {
  const gone = await boot().activate(["tsl-pages-v3", "tsl-assets-v3", "tsl-api-v3"]);
  assert.deepEqual(gone, ["tsl-api-v3"]);
});
