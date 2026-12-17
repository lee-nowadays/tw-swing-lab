// Cloudflare Pages Function：把 /api/* 轉給 Render 上的後端，並帶上只有這裡知道的 API_KEY。
// 整個網站（含 /api）由 Cloudflare Access 保護，只有你的 Google 帳號進得來。
// 需要在 Pages 專案設定兩個環境變數：API_ORIGIN（例如 https://tw-swing-lab-api.onrender.com）、API_KEY。
export async function onRequest({ request, env }) {
  const url = new URL(request.url);
  const target = env.API_ORIGIN.replace(/\/$/, "") + url.pathname + url.search;
  const headers = new Headers();
  headers.set("X-Api-Key", env.API_KEY);
  const type = request.headers.get("content-type");
  if (type) headers.set("content-type", type);
  const init = { method: request.method, headers };
  if (!["GET", "HEAD"].includes(request.method)) init.body = await request.arrayBuffer();
  const resp = await fetch(target, init);
  return new Response(resp.body, { status: resp.status, headers: { "content-type": resp.headers.get("content-type") || "application/json", "cache-control": "no-store" } });
}
