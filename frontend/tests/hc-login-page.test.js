// 密碼頁：登入過期或登出後，把這台裝置存的資料清掉（還登入著、離線、有還沒存上網站的設定時不清）
import { test } from "node:test";
import assert from "node:assert/strict";
import vm from "node:vm";
import { readFileSync } from "node:fs";
import { onRequest } from "../functions/_middleware.js";

const env = { SITE_PASSWORD: "made-up" };
const get = (path, init) => onRequest({ request: new Request(`https://site.test${path}`, init), env, next: async () => new Response("ok") });

// 跑密碼頁裡的程式。answer：這時 /api 會回什麼
async function visit(stored, answer) {
  const page = await (await get("/holdings")).text();
  const scripts = [...page.matchAll(/<script>([\s\S]*?)<\/script>/g)].map((m) => m[1]);
  const data = new Map(Object.entries(stored)), kept = new Set(["tsl-pages-v4", "tsl-api-v4"]);
  const localStorage = { get length() { return data.size; }, key: (i) => [...data.keys()][i] ?? null, getItem: (k) => data.get(k) ?? null, removeItem: (k) => data.delete(k) };
  const caches = { keys: async () => [...kept], delete: async (k) => kept.delete(k) };
  for (const s of scripts) await vm.runInNewContext(s, { localStorage, caches, fetch: answer });
  return { left: [...data.keys()].sort(), caches: [...kept] };
}
const loggedOut = (path) => get(path);
const STORED = { "api:/holdings": "[]", "api:/trades": "[]", settings: "{}", capital: "1", capital_us: "1", stage4: "1", core_swap: "{}", show_why: "1", push_hidden: "1" };

test("登出後的密碼頁：持股、設定、離線存檔都清掉，其他小偏好留著", async () => {
  assert.deepEqual(await visit(STORED, loggedOut), { left: ["push_hidden", "show_why"], caches: [] });
});

test("有還沒存上網站的設定：設定留著，下次登入再存；持股還是清掉", async () => {
  const r = await visit({ ...STORED, settings_unsaved: '["capital"]' }, loggedOut);
  assert.ok(r.left.includes("settings") && r.left.includes("settings_unsaved") && r.left.includes("capital"));
  assert.ok(!r.left.some((k) => k.startsWith("api:")));
  // 舊版只存在這台、還沒搬上網站的本金也一樣
  assert.deepEqual((await visit({ capital: "1", "api:/today": "{}" }, loggedOut)).left, ["capital"]);
});

test("其實還登入著（從別的網站點連結進來）、離線、後端出錯：什麼都不清", async () => {
  const all = { left: Object.keys(STORED).sort(), caches: ["tsl-pages-v4", "tsl-api-v4"] };
  assert.deepEqual(await visit(STORED, async () => Response.json({ ok: true })), all);
  assert.deepEqual(await visit(STORED, async () => { throw new TypeError("offline"); }), all);
  assert.deepEqual(await visit(STORED, async () => Response.json({ detail: "需要 API key" }, { status: 401 })), all);
  assert.deepEqual(await visit(STORED, async () => new Response("離線中", { status: 503 })), all);
});

test("打錯 8 次要等一下，訊息寫得出來怎麼辦", async () => {
  const send = (password) => get("/login", { method: "POST", headers: { "content-type": "application/x-www-form-urlencoded", "cf-connecting-ip": "198.51.100.7" }, body: new URLSearchParams({ password }).toString() });
  const all = await Promise.all(Array.from({ length: 20 }, (_, i) => send(`wrong${i}`)));
  const got = all.map((r) => r.status);
  assert.match(await all.find((r) => r.status === 429).text(), /15 分鐘後再試，或改用其他網路/);
  assert.equal(got.filter((s) => s === 401).length, 8);
  assert.equal(got.filter((s) => s === 429).length, 12);
});

test("打錯幾次再打對：照樣登入", async () => {
  const send = (password) => get("/login", { method: "POST", headers: { "content-type": "application/x-www-form-urlencoded", "cf-connecting-ip": "198.51.100.8" }, body: new URLSearchParams({ password, next: "/holdings" }).toString() });
  assert.equal((await send("wrong")).status, 401);
  for (let i = 0; i < 12; i++) assert.equal((await send("made-up")).headers.get("location"), "/holdings");
});

test("service worker：說「需要登入」才清離線存檔；別的 401 不是登出，留著", async () => {
  const src = readFileSync(new URL("../public/sw.js", import.meta.url), "utf-8");
  const after = async (body) => {
    const on = {}, names = new Set(["tsl-pages-v3", "tsl-api-v4"]);
    const caches = { keys: async () => [...names], delete: async (k) => names.delete(k) };
    const self = { addEventListener: (k, f) => { on[k] = f; }, location: { origin: "https://site.test" }, skipWaiting() {}, clients: {} };
    vm.runInNewContext(src, { self, caches, fetch: async () => new Response(body, { status: 401 }), URL, Response, Headers });
    const r = await new Promise((ok, no) => on.fetch({ request: { url: "https://site.test/api/holdings", method: "GET", mode: "cors" }, respondWith: (p) => Promise.resolve(p).then(ok, no) }));
    assert.equal(r.status, 401);
    assert.equal(await r.text(), body); // 頁面還是讀得到內容
    return [...names];
  };
  assert.deepEqual(await after('{"detail":"需要登入"}'), []);
  assert.deepEqual(await after('{"detail":"需要 API key"}'), ["tsl-pages-v3", "tsl-api-v4"]);
  assert.deepEqual(await after("<html>"), ["tsl-pages-v3", "tsl-api-v4"]);
});
