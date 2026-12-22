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

function page(message, status = 200) {
  const html = `<!doctype html><html lang="zh-Hant"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex">
<title>登入</title><style>
body{font-family:system-ui,-apple-system,"Noto Sans TC",sans-serif;display:flex;min-height:100vh;align-items:center;justify-content:center;margin:0;background:#f6f7f9;color:#222}
form{background:#fff;padding:28px;border-radius:12px;box-shadow:0 2px 12px rgba(0,0,0,.08);width:min(320px,86vw)}
h1{font-size:18px;margin:0 0 16px}input{width:100%;box-sizing:border-box;padding:10px;font-size:16px;border:1px solid #ccc;border-radius:8px}
button{margin-top:12px;width:100%;padding:10px;font-size:16px;border:0;border-radius:8px;background:#2563eb;color:#fff}
p{color:#c0392b;font-size:14px;margin:10px 0 0}
@media(prefers-color-scheme:dark){body{background:#111;color:#eee}form{background:#1c1c1e}input{background:#111;color:#eee;border-color:#444}}
</style></head><body><form method="post" action="/login">
<h1>台股每日買點</h1><input type="password" name="password" placeholder="密碼" autocomplete="current-password" autofocus required>
<button type="submit">進入</button>${message ? `<p>${message}</p>` : ""}</form></body></html>`;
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
  if (!password) return page("網站還沒設定密碼（Cloudflare Pages 的 SITE_PASSWORD）。", 503);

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
    if (tooMany(ip)) return page("錯太多次了，請 15 分鐘後再試。", 429);
    const form = await request.formData();
    const given = String(form.get("password") || "");
    if (same(await token(given), expected)) {
      FAILS.delete(ip);
      return new Response(null, {
        status: 303,
        headers: {
          location: "/",
          "set-cookie": `${COOKIE}=${expected}; Path=/; Max-Age=${MAX_AGE}; HttpOnly; Secure; SameSite=Strict`,
        },
      });
    }
    noteFail(ip);
    await new Promise((r) => setTimeout(r, 1500)); // 拖慢亂猜
    return page("密碼不對。", 401);
  }

  if (same(readCookie(request, COOKIE), expected)) return next();

  if (url.pathname.startsWith("/api/")) {
    return new Response(JSON.stringify({ detail: "需要登入" }), {
      status: 401,
      headers: { "content-type": "application/json", "cache-control": "no-store" },
    });
  }
  return page("");
}
