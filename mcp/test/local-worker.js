// 在本機把真正的連接器跑起來（wrangler 內附的 miniflare），GitHub 和後端都是假的，不連外網。
// 檔名不是 .mjs：它是給 connect.test.mjs、update.test.mjs 用的，自己不是測試。
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const req = createRequire(import.meta.url);
let tools = null;
try {
  tools = { esbuild: createRequire(req.resolve("wrangler"))("esbuild"), ...createRequire(req.resolve("wrangler"))("miniflare") };
} catch { /* 沒有 npm install 過 mcp/：這組測試略過 */ }
export const ready = !!tools;

const SRC = process.env.MCP_SRC || fileURLToPath(new URL("../src/index.js", import.meta.url));
export const BASE = "http://localhost:18937";

// edit：先改原始碼再打包（用來做出舊格式的連線、只開某幾組的樣子），which 是改哪個檔
export async function build(edit, { file = SRC, which = "index" } = {}) {
  const plugin = { name: "edit", setup(b) { b.onLoad({ filter: new RegExp(`mcp/src/${which}\\.js$`) }, (a) => ({ contents: edit(readFileSync(a.path, "utf-8")), loader: "js" })); } };
  const out = await tools.esbuild.build({
    entryPoints: [file], bundle: true, format: "esm", write: false, platform: "node", target: "es2022", logLevel: "error",
    conditions: ["workerd", "worker", "browser", "import"], mainFields: ["module", "main"], external: ["cloudflare:*", "node:*"],
    nodePaths: [fileURLToPath(new URL("../node_modules", import.meta.url))], plugins: edit ? [plugin] : [],
  });
  return out.outputFiles[0].text;
}

export const taipei = () => new Date(Date.now() + 8 * 3600e3).toISOString().slice(0, 10);
const iso = (ms) => new Date(ms).toISOString().slice(0, 19) + "Z";
const J = (x, status = 200) => Response.json(x, { status });

// site：接真的網站後端（tests/test_voice_site.py 開的），不給就用假的
export async function start({ script, password = "alpha-old", details = true, site }) {
  const dir = mkdtempSync(join(tmpdir(), "tsl-mcp-"));
  const world = { runs: [], dispatched: 0, lastRun: { date: taipei(), complete: true }, nextId: 100, voice: [], answer: () => J({ saved: false, id: 7, minutes: 15, changes: [] }) };
  world.addRun = (at, conclusion) => {
    const id = world.nextId++;
    world.runs.push({ id, created_at: iso(at), run_started_at: iso(at), updated_at: iso(at), status: "completed", conclusion, html_url: `u/${id}` });
    return id;
  };
  async function outbound(request) {
    const u = new URL(request.url);
    if (site && u.hostname === "backend.example") {
      const body = request.method === "GET" ? undefined : await request.text();
      return fetch(site + u.pathname + u.search, { method: request.method, body, headers: { "x-api-key": request.headers.get("x-api-key"), "content-type": "application/json" } });
    }
    if (u.pathname === "/api/today") return J({ ready: true });
    if (u.pathname === "/api/freshness") return J({ last_run: world.lastRun, incomplete_days: [], notes: [] });
    if (/^\/api\/(voice|look)\//.test(u.pathname)) {
      const text = await request.text();
      const got = { method: request.method, path: u.pathname + u.search, key: request.headers.get("x-api-key"), body: text ? JSON.parse(text) : null };
      world.voice.push(got);
      return world.answer(got);
    }
    if (u.pathname.endsWith("/dispatches")) {
      world.dispatched += 1;
      const body = JSON.parse(await request.text());
      const id = world.addRun(Date.now(), "failure"); // 自己按的這次是失敗
      // GitHub：要求了才回編號（200），不然是 204
      return details && body.return_run_details ? J({ workflow_run_id: id }) : new Response(null, { status: 204 });
    }
    const one = u.pathname.match(/\/actions\/runs\/(\d+)$/);
    if (one) { const r = world.runs.find((x) => x.id === Number(one[1])); return r ? J(r) : J({}, 404); }
    if (u.pathname.endsWith("/daily.yml/runs")) {
      const from = (u.searchParams.get("created") || "").replace(">=", "");
      const list = world.runs.filter((r) => r.created_at >= from).sort((a, b) => b.created_at.localeCompare(a.created_at));
      return J({ workflow_runs: list.slice(0, Number(u.searchParams.get("per_page"))) });
    }
    return J({}, 404);
  }
  const options = (code, pw, vars) => tools.convertV4MiniflareOptions({
    defaultPersistRoot: dir, kvPersist: dir, modules: true, script: code, compatibilityDate: "2026-11-01",
    compatibilityFlags: ["nodejs_compat", "global_fetch_strictly_public"], kvNamespaces: ["OAUTH_KV"], outboundService: outbound,
    bindings: { SITE_PASSWORD: pw, API_KEY: "k", API_ORIGIN: "http://backend.example", GITHUB_API: "http://gh.example",
      MCP_RESOURCE: `${BASE}/mcp`, GITHUB_REPO: "x/y", GITHUB_TOKEN: "t", ...vars },
  });
  const mf = new tools.Miniflare(options(script, password));
  const f = (path, init = {}) => mf.dispatchFetch(BASE + path, { redirect: "manual", ...init });
  const form = (o, headers = {}) => ({ method: "POST", headers: { "content-type": "application/x-www-form-urlencoded", ...headers }, body: new URLSearchParams(o).toString() });

  // 照 Claude 的順序走一遍 OAuth：登記、開登入頁、輸入密碼、換 token
  // record：登入頁勾了哪幾個；seen 收下看到的登入頁
  async function connect(pw, ip = "203.0.113.1", record = [], seen = {}) {
    const reg = await (await f("/oauth/register", { method: "POST", headers: { "content-type": "application/json" },
      body: JSON.stringify({ client_name: "c", redirect_uris: ["https://client.example/cb"], token_endpoint_auth_method: "none" }) })).json();
    const verifier = "b".repeat(64);
    const challenge = Buffer.from(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(verifier))).toString("base64url");
    const page = await f("/authorize?" + new URLSearchParams({ response_type: "code", client_id: reg.client_id, redirect_uri: "https://client.example/cb",
      code_challenge: challenge, code_challenge_method: "S256", scope: "tsl", state: "s", resource: `${BASE}/mcp` }));
    seen.first = await page.text();
    const handle = seen.first.match(/name="handle" value="([^"]+)"/)[1];
    const cookie = page.headers.getSetCookie().map((x) => x.split(";")[0]).join("; ");
    const login = (password) => f("/authorize", form([["decision", "approve"], ["password", password], ["handle", handle], ...record.map((x) => ["record", x])], { cookie, "cf-connecting-ip": ip }));
    for (const wrong of [].concat(pw).slice(0, -1)) seen.last = await (await login(wrong)).text(); // 前面幾個是打錯的
    const ok = await login([].concat(pw).at(-1));
    if (ok.status !== 302) return { status: ok.status };
    const t = await (await f("/oauth/token", form({ grant_type: "authorization_code", code: new URL(ok.headers.get("location")).searchParams.get("code"),
      redirect_uri: "https://client.example/cb", client_id: reg.client_id, code_verifier: verifier, resource: `${BASE}/mcp` }))).json();
    return { status: 302, client: reg.client_id, ...t };
  }
  const rpc = (token, method, params) => f("/mcp", { method: "POST",
    headers: { authorization: `Bearer ${token}`, "content-type": "application/json", accept: "application/json, text/event-stream", "mcp-protocol-version": "2025-06-18" },
    body: JSON.stringify({ jsonrpc: "2.0", id: 1, method, params }) });
  const body = async (r) => { const t = await r.text(); return JSON.parse(t.startsWith("{") ? t : t.split("\n").find((l) => l.startsWith("data:")).slice(5)); };
  const kv = () => mf.getKVNamespace("OAUTH_KV");
  return {
    world, f, form, connect, rpc, kv,
    // 照瀏覽器那樣打開登入頁、送出（送到同一個網址）。回傳的 send 可以連送好幾次
    page: async () => {
      const reg = await (await f("/oauth/register", { method: "POST", headers: { "content-type": "application/json" },
        body: JSON.stringify({ client_name: "c", redirect_uris: ["https://client.example/cb"], token_endpoint_auth_method: "none" }) })).json();
      const verifier = "b".repeat(64), challenge = Buffer.from(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(verifier))).toString("base64url");
      const path = "/authorize?" + new URLSearchParams({ response_type: "code", client_id: reg.client_id, redirect_uri: "https://client.example/cb", code_challenge: challenge, code_challenge_method: "S256", scope: "tsl", state: "s", resource: `${BASE}/mcp` });
      const read = async (r) => { const html = await r.text(); return { status: r.status, html, handle: html.match(/name="handle" value="([^"]+)"/)?.[1], cookie: r.headers.getSetCookie().map((x) => x.split(";")[0]).join("; "), location: r.headers.get("location") }; };
      const send = async (p, password = "alpha-old", record = [], cookie = p.cookie) => read(await f(path, form([["decision", "approve"], ["password", password], ["handle", p.handle], ...record.map((x) => ["record", x])], { cookie })));
      const token = async (location) => (await (await f("/oauth/token", form({ grant_type: "authorization_code", code: new URL(location).searchParams.get("code"), redirect_uri: "https://client.example/cb", client_id: reg.client_id, code_verifier: verifier, resource: `${BASE}/mcp` }))).json());
      return { ...(await read(await f(path))), send, token };
    },
    // 在登入頁送一次密碼
    tryLogin: async (password, ip) => { const r = await f("/authorize", form({ decision: "approve", password, handle: "x" }, { "cf-connecting-ip": ip })); await r.text(); return r.status; },
    tools: async (token) => (await body(await rpc(token, "tools/list", {}))).result.tools,
    call: async (token, name, args = {}) => JSON.parse((await body(await rpc(token, "tools/call", { name, arguments: args }))).result.content[0].text),
    raw: async (token, name, args = {}) => body(await rpc(token, "tools/call", { name, arguments: args })),
    init: async (token) => (await body(await rpc(token, "initialize", { protocolVersion: "2025-06-18", capabilities: {}, clientInfo: { name: "t", version: "1" } }))).result,
    refresh: async (c) => ({ client: c.client, ...(await (await f("/oauth/token", form({ grant_type: "refresh_token", refresh_token: c.refresh_token, client_id: c.client }))).json()) }),
    grants: async () => { const k = await kv(); return Promise.all((await k.list({ prefix: "grant:" })).keys.map(async (g) => JSON.parse(await k.get(g.name)))); },
    redeploy: (code, pw = password, vars = {}) => mf.setOptions(options(code, pw, vars)),
    stop: async () => { await mf.dispose(); rmSync(dir, { recursive: true, force: true }); },
  };
}
