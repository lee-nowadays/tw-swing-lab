// service worker：手機存不下時照給剛抓到的；?t= 那種每次不同的網址不存
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import vm from "node:vm";

const src = readFileSync(new URL("../public/sw.js", import.meta.url), "utf-8");
const ORIGIN = "https://site.test";
function boot({ full = false } = {}) {
  const on = {}, puts = [];
  const old = Response.json([{ shares: 2000 }]);
  const cache = { put: async (r) => { puts.push(typeof r === "string" ? r : r.url); if (full) throw new DOMException("full", "QuotaExceededError"); }, keys: async () => [], delete: async () => true };
  const caches = { open: async () => cache, keys: async () => [], match: async (r, { cacheName }) => (cacheName.includes("api") ? old.clone() : undefined) };
  const fetch = async (r) => {
    const p = new URL(r.url).pathname;
    const [body, type] = p.startsWith("/api/") ? [JSON.stringify([{ shares: 7000 }]), "application/json"] : p.startsWith("/assets/") ? ["x", "text/javascript"] : ["<html>new", "text/html"];
    return Object.defineProperty(new Response(body, { headers: { "content-type": type } }), "type", { value: "basic" });
  };
  const self = { addEventListener: (k, f) => { on[k] = f; }, location: { origin: ORIGIN }, skipWaiting() {}, clients: {} };
  vm.runInNewContext(src, { self, caches, fetch, URL, Response, Headers });
  const get = (path, mode = "cors") => new Promise((ok, no) => on.fetch({ request: { url: ORIGIN + path, method: "GET", mode }, respondWith: (p) => Promise.resolve(p).then(ok, no) }));
  return { get, puts };
}
// clone 出來的沒有 type：sw.js 只看原本那份的

test("存不下（空間滿了）：給剛抓到的，不退回舊的、不標成離線", async () => {
  const { get, puts } = boot({ full: true });
  const r = await get("/api/holdings");
  assert.equal((await r.json())[0].shares, 7000);
  assert.equal(r.headers.get("x-offline"), null);
  assert.equal(await (await get("/holdings", "navigate")).text(), "<html>new");
  assert.equal(await (await get("/assets/a.js")).text(), "x");
  assert.equal(puts.length, 3);
});

test("每次不同的 ?t= 不存；查代號的 ?q= 要存（離線時投入金額要用）", async () => {
  const { get, puts } = boot();
  assert.equal((await (await get("/api/holdings?t=1766600000000")).json())[0].shares, 7000);
  assert.deepEqual(puts, []);
  await get("/api/stocks?q=0050");
  await get("/api/holdings");
  assert.deepEqual(puts.map((u) => u.replace(ORIGIN, "")), ["/api/stocks?q=0050", "/api/holdings"]);
  assert.match(src, /VERSION = "v4"/); // 改了存的規則要加一，舊的才會清掉
});
