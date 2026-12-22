// 讓網站加到手機主畫面後，沒網路時還能看上次載入過的頁面和資料。
// - 網頁本身（index.html）：先連網，連不上就用上次存的。密碼頁（no-store）不存。
// - /assets/*（檔名含 hash）：存過就直接用。
// - /api 的 GET：先連網，成功就存一份；連不上就回上次存的，並加 x-offline: 1 讓頁面知道是舊資料。
// - 寫入（POST/PUT/DELETE）、/login、/logout 一律直接走網路，不存。登出時清掉所有存的資料。
const VERSION = "v1";
const PAGES = `tsl-pages-${VERSION}`;
const ASSETS = `tsl-assets-${VERSION}`;
const API = `tsl-api-${VERSION}`;
const MAX_ASSETS = 60;

self.addEventListener("install", () => self.skipWaiting());

self.addEventListener("activate", (event) => {
  event.waitUntil((async () => {
    const keep = [PAGES, ASSETS, API];
    for (const k of await caches.keys()) if (!keep.includes(k)) await caches.delete(k);
    await self.clients.claim();
  })());
});

async function clearAll() {
  for (const k of await caches.keys()) await caches.delete(k);
}

async function trim(name, max) {
  const cache = await caches.open(name);
  const keys = await cache.keys();
  for (const k of keys.slice(0, Math.max(0, keys.length - max))) await cache.delete(k);
}

function cacheable(resp) {
  return resp.ok && resp.type === "basic" && !resp.redirected;
}

async function page(request) {
  try {
    const resp = await fetch(request);
    const noStore = (resp.headers.get("cache-control") || "").includes("no-store");
    const html = (resp.headers.get("content-type") || "").includes("text/html");
    // 只存網站本身；密碼頁是 no-store，不存，避免離線時一直看到密碼頁
    if (cacheable(resp) && html && !noStore) {
      const cache = await caches.open(PAGES);
      await cache.put("/", resp.clone());
    }
    return resp;
  } catch {
    const cached = await caches.match("/", { cacheName: PAGES });
    return cached || new Response("離線中，這台手機還沒存過網站，連上網路再開一次。", {
      status: 503, headers: { "content-type": "text/plain; charset=utf-8" },
    });
  }
}

async function asset(request) {
  const cached = await caches.match(request, { cacheName: ASSETS });
  if (cached) return cached;
  const resp = await fetch(request);
  if (cacheable(resp)) {
    const cache = await caches.open(ASSETS);
    await cache.put(request, resp.clone());
    trim(ASSETS, MAX_ASSETS);
  }
  return resp;
}

async function api(request) {
  try {
    const resp = await fetch(request);
    if (cacheable(resp) && (resp.headers.get("content-type") || "").includes("json")) {
      const cache = await caches.open(API);
      await cache.put(request, resp.clone());
    }
    if (resp.status === 401) await clearAll(); // 登入過期或換了密碼：舊資料不留
    return resp;
  } catch {
    const cached = await caches.match(request, { cacheName: API });
    if (cached) {
      const headers = new Headers(cached.headers);
      headers.set("x-offline", "1");
      return new Response(cached.body, { status: 200, headers });
    }
    return new Response(JSON.stringify({ detail: "離線中，這份資料還沒存過" }), {
      status: 503, headers: { "content-type": "application/json" },
    });
  }
}

self.addEventListener("fetch", (event) => {
  const { request } = event;
  const url = new URL(request.url);
  if (url.origin !== self.location.origin || request.method !== "GET") return;
  if (url.pathname === "/logout") {
    event.respondWith(clearAll().then(() => fetch(request)));
    return;
  }
  if (url.pathname === "/login" || url.pathname === "/sw.js") return;
  if (request.mode === "navigate") event.respondWith(page(request));
  else if (url.pathname.startsWith("/assets/")) event.respondWith(asset(request));
  else if (url.pathname.startsWith("/api/")) event.respondWith(api(request));
});
