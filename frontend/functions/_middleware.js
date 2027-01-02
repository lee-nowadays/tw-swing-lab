// 整個網站（網頁和 /api）的密碼門。密碼放在 Cloudflare Pages 的環境變數 SITE_PASSWORD，
// repo 裡沒有。登入後發一個 90 天的 cookie，內容是用密碼算出來的簽章，換密碼就全部登出。
const COOKIE = "tsl_auth";
const MAX_AGE = 60 * 60 * 24 * 90;

async function token(password) {
  const enc = new TextEncoder();
  const key = await crypto.subtle.importKey("raw", enc.encode(password), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  const sig = await crypto.subtle.sign("HMAC", key, enc.encode("tw-swing-lab-login-v1"));
  return [...new Uint8Array(sig)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

function same(a, b) {
  if (a.length !== b.length) return false;
  let diff = 0;
  for (let i = 0; i < a.length; i++) diff |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return diff === 0;
}

function readCookie(request, name) {
  const raw = request.headers.get("cookie") || "";
  for (const part of raw.split(";")) {
    const [k, ...v] = part.trim().split("=");
    if (k === name) return v.join("=");
  }
  return "";
}

// 登入後回到原本要去的頁面（12/23 審查：以前一律回首頁）。只收站內路徑，擋掉 //example.com 這種跳到別站的
export function safeNext(v) {
  const s = String(v || "");
  return /^\/(?!\/)[\w\-./?=&%#+,:]*$/.test(s) && !s.startsWith("/login") && !s.startsWith("/logout") ? s : "/";
}

// 看到密碼頁＝登出了或登入過期：把這台裝置存的持倉、設定和離線存檔清掉（docs/PWA.md 說的「一起清掉」）。
// - 先問一次 /api，回「需要登入」才清：從別的網站點連結進來時，還登入著也會先看到這頁；離線、後端出錯也不清。
// - 還沒存上網站的設定留著，下次登入會再存（settings.js）。沒有 settings 只有 capital 那幾個，是舊版還沒搬上網站的，也留著。
// - 不移除 service worker，手機推播照常。
const FORGET = `(async () => {
  const r = await fetch("/api/health", { cache: "no-store" });
  if (r.status !== 401 || (await r.json()).detail !== "需要登入") return;
  const all = Array.from({ length: localStorage.length }, (_, i) => localStorage.key(i));
  const saved = localStorage.getItem("settings") && !localStorage.getItem("settings_unsaved");
  const mine = ["settings", "capital", "capital_us", "stage4", "core_swap"];
  for (const k of all) if (k.startsWith("api:") || (saved && mine.includes(k))) localStorage.removeItem(k);
  for (const k of await caches.keys()) await caches.delete(k);
})().catch(() => {});`;

function page(message, status = 200, next = "/") {
  const html = `<!doctype html><html lang="zh-Hant"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex">
<title>登入</title><style>
body{font-family:system-ui,-apple-system,"Noto Sans TC",sans-serif;display:flex;min-height:100vh;align-items:center;justify-content:center;margin:0;background:#1a1d23;color:#eef0f3}
form{background:#262a33;padding:28px;border-radius:12px;box-shadow:0 2px 12px rgba(0,0,0,.08);width:min(320px,86vw)}
h1{font-size:18px;margin:0 0 16px}input{width:100%;box-sizing:border-box;padding:10px;font-size:16px;border:1px solid #3a3f4a;border-radius:8px;background:#30343e;color:#eef0f3}
button{margin-top:12px;width:100%;padding:10px;font-size:16px;border:0;border-radius:8px;background:#7aa7ff;color:#1a1d23;font-weight:600}
p{color:#ff7b72;font-size:14px;margin:10px 0 0}
</style></head><body><form method="post" action="/login"><input type="hidden" name="next" value="${safeNext(next).replace(/&/g, "&amp;").replace(/"/g, "&quot;")}">
<h1>台股每日買點</h1><input type="password" name="password" placeholder="密碼" autocomplete="current-password" autofocus required>
<button type="submit">登入</button>${message ? `<p>${message}</p>` : ""}</form><script>${FORGET}</script></body></html>`;
  return new Response(html, {
    status,
    headers: { "content-type": "text/html; charset=utf-8", "cache-control": "no-store", "x-robots-tag": "noindex" },
  });
}

// 猜密碼次數限制：同一個 IP 15 分鐘內錯 8 次就先擋 15 分鐘（獨立審查 e-15）。
// 只記在這台 Cloudflare 機器的記憶體裡，換機器會重算，所以只是多一道關卡；真正的保護還是密碼本身夠長。
const FAILS = new Map();
const WINDOW_MS = 15 * 60 * 1000;
const MAX_FAILS = 8;
export function tooMany(ip, now = Date.now(), fails = FAILS) {
  const x = fails.get(ip);
  return !!x && now - x.first < WINDOW_MS && x.n >= MAX_FAILS;
}
export function noteFail(ip, now = Date.now(), fails = FAILS) {
  const x = fails.get(ip);
  if (!x || now - x.first >= WINDOW_MS) fails.set(ip, { first: now, n: 1 });
  else x.n += 1;
  if (fails.size > 5000) fails.clear();
}

// 加到主畫面要用的檔案（不含任何資料），沒登入也要拿得到，手機才抓得到圖示和 app 設定
const PUBLIC = /^\/(manifest\.webmanifest|sw\.js|icons\/[\w.-]+\.png)$/;

export async function onRequest({ request, env, next }) {
  if (PUBLIC.test(new URL(request.url).pathname)) return next();

  const password = env.SITE_PASSWORD;
  if (!password) return page("網站尚未設定密碼（Cloudflare Pages 的 SITE_PASSWORD）。", 503);

  const url = new URL(request.url);
  const expected = await token(password);

  if (url.pathname === "/logout") {
    return new Response(null, {
      status: 303,
      headers: { location: "/", "set-cookie": `${COOKIE}=; Path=/; Max-Age=0; HttpOnly; Secure; SameSite=Strict` },
    });
  }

  if (url.pathname === "/login" && request.method === "POST") {
    const ip = request.headers.get("cf-connecting-ip") || "?";
    const form = await request.formData();
    if (tooMany(ip)) return page("密碼錯誤次數過多，請 15 分鐘後再試，或改用其他網路。", 429);
    noteFail(ip); // 每送出一次算一次，打對了就清掉
    const given = String(form.get("password") || "");
    if (same(await token(given), expected)) {
      FAILS.delete(ip);
      return new Response(null, {
        status: 303,
        headers: {
          location: safeNext(form.get("next")),
          "set-cookie": `${COOKIE}=${expected}; Path=/; Max-Age=${MAX_AGE}; HttpOnly; Secure; SameSite=Strict`,
        },
      });
    }
    await new Promise((r) => setTimeout(r, 1500)); // 拖慢亂猜
    return page("密碼錯誤。", 401, form.get("next"));
  }

  if (same(readCookie(request, COOKIE), expected)) {
    const resp = await next();
    // 90 天從最後一次打開網站算（12/23 審查：以前從登入那天算，常用的人也會突然被登出）；只在打開頁面時續，不在每個 /api
    if (request.method === "GET" && !url.pathname.startsWith("/api/") && (request.headers.get("sec-fetch-mode") || "navigate") === "navigate") {
      const out = new Response(resp.body, resp);
      out.headers.append("set-cookie", `${COOKIE}=${expected}; Path=/; Max-Age=${MAX_AGE}; HttpOnly; Secure; SameSite=Strict`);
      return out;
    }
    return resp;
  }

  if (url.pathname.startsWith("/api/")) {
    return new Response(JSON.stringify({ detail: "需要登入" }), {
      status: 401,
      headers: { "content-type": "application/json", "cache-control": "no-store" },
    });
  }
  return page("", 200, url.pathname + url.search);
}
