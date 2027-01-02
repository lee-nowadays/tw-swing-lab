// 讓網站加到手機主畫面後，沒網路時還能看上次載入過的頁面和資料。
// - 網頁本身（index.html）：先連網，連不上就用上次存的。密碼頁（no-store）不存。
// - /assets/*（檔名含 hash）：存過就直接用。
// - /api 的 GET：先連網，成功就存一份；連不上就回上次存的，並加 x-offline: 1 讓頁面知道是舊資料。
//   網址有 t＝時間的（一定要最新的那種）不存：每次網址都不同，存了也用不到，只會越積越多。
// - 存不下（手機空間滿了）不算連不上：剛抓到的照樣給。
// - 寫入（POST/PUT/DELETE）、/login、/logout 一律直接走網路，不存。登出時清掉所有存的資料。
// 網頁和程式存的規則沒變，名字就不要跟著換：一起清掉的話，換版後第一次離線會打不開
const PAGES = "tsl-pages-v3";
const ASSETS = "tsl-assets-v3";
const VERSION = "v4"; // v4：清掉以前多存的、用不到的那些
const API = `tsl-api-${VERSION}`;
const MAX_ASSETS = 300; // 舊版的檔案也在裡面：太小會把新舊兩版共用的（最早存的）先刪掉，離線時那一頁就空白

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

async function store(name, key, resp) {
  await resp.clone().arrayBuffer(); // 收到一半斷線：這裡會丟錯，照樣退回上次存的
  try { await (await caches.open(name)).put(key, resp); } catch { /* 存不下就算了 */ }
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
    if (cacheable(resp) && html && !noStore) await store(PAGES, "/", resp.clone());
    return resp;
  } catch {
    const cached = await caches.match("/", { cacheName: PAGES });
    return cached || new Response("目前離線，這台裝置沒有暫存資料，請連上網路後重新開啟。", {
      status: 503, headers: { "content-type": "text/plain; charset=utf-8" },
    });
  }
}

async function asset(request) {
  const cached = await caches.match(request, { cacheName: ASSETS });
  if (cached) return cached;
  const resp = await fetch(request);
  // 登入過期、或換新版後舊檔名不見時，拿到的是網頁不是程式；存起來那一頁就一直打不開
  if (cacheable(resp) && !(resp.headers.get("content-type") || "").includes("text/html")) {
    await store(ASSETS, request, resp.clone());
    trim(ASSETS, MAX_ASSETS);
  }
  return resp;
}

async function api(request) {
  try {
    const resp = await fetch(request);
    if (cacheable(resp) && (resp.headers.get("content-type") || "").includes("json") && !new URL(request.url).searchParams.has("t")) {
      await store(API, request, resp.clone());
    }
    // 登入過期或換了密碼（_middleware.js 回「需要登入」）：舊資料不留。別的 401 不是登出，留著離線時看
    if (resp.status === 401 && (await resp.clone().text()).includes("需要登入")) await clearAll();
    return resp;
  } catch {
    const cached = await caches.match(request, { cacheName: API });
    if (cached) {
      const headers = new Headers(cached.headers);
      headers.set("x-offline", "1");
      return new Response(cached.body, { status: 200, headers });
    }
    return new Response(JSON.stringify({ detail: "目前離線，這項資料沒有暫存" }), {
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

// 手機推播（12/23）：規則有變時後端推一則；點了打開網站
self.addEventListener("push", (event) => {
  let d = {};
  try { d = event.data ? event.data.json() : {}; } catch { d = { body: event.data ? event.data.text() : "" }; }
  event.waitUntil(self.registration.showNotification(d.title || "台股每日買點", {
    body: d.body || "", icon: "/icons/icon-192.png", badge: "/icons/icon-192.png", data: { url: d.url || "/" },
  }));
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const url = (event.notification.data && event.notification.data.url) || "/";
  event.waitUntil((async () => {
    const all = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
    for (const c of all) {
      try {
        const w = await c.focus();
        if (w && "navigate" in w) await w.navigate(url).catch(() => {});
        return w;
      } catch { /* 這個視窗叫不起來，換下一個 */ }
    }
    return self.clients.openWindow(url);
  })());
});
