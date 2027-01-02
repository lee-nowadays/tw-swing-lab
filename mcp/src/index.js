// tw-swing-lab 的 MCP 連接器：讓 Claude（包括每天的雲端排程）查燈號、看持倉、跑每日更新，也可以用講的記一筆（record.js）。
// - 登入：OAuth，登入頁輸入網站同一組密碼（SITE_PASSWORD）。
// - 記一筆：登入頁勾了才有那幾個工具；沒勾、或以前就連上的，只能看。
// - 讀資料：轉給 Render 上的後端（API_ORIGIN + API_KEY），和網站走同一條路。
// - 每日更新：按 GitHub Actions 的「每日更新」（workflow_dispatch），最近一次記在 KV（tsl: 開頭）。
//   今天的資料已經完整時不再重跑（除非 force）。
import { OAuthProvider, AuthorizationError, OAuthError } from "@cloudflare/workers-oauth-provider";
import { McpServer } from "@modelcontextprotocol/server";
import { createMcpHandler, getMcpAuthContext } from "agents/mcp/server";
import { env as workerEnv } from "cloudflare:workers";
import { z } from "zod";
import { loginGuard } from "./guard.js";
import { buildPicks, unavailable } from "./picks.js";
import { registerLook } from "./look.js";
import { AREAS, GROUPS, RULES, opened, registerRecord } from "./record.js";

const SCOPE = "tsl";
const JOB_KEY = "tsl:last-job";
const PW_KEY = "tsl:login-mark";
const DATE = /^\d{4}-\d{2}-\d{2}$/;

// ---------- 小工具 ----------

const escape = (v) => String(v).replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
const text = (value) => ({ content: [{ type: "text", text: typeof value === "string" ? value : JSON.stringify(value, null, 1) }] });
const fail = (message) => ({ content: [{ type: "text", text: message }], isError: true });
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function digest(value) {
  const key = await crypto.subtle.importKey("raw", new TextEncoder().encode("tw-swing-lab-mcp"), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  return new Uint8Array(await crypto.subtle.sign("HMAC", key, new TextEncoder().encode(value)));
}

async function passwordOk(given, expected) {
  if (!expected) return false;
  const [a, b] = await Promise.all([digest(given), digest(expected)]);
  let diff = 0;
  for (let i = 0; i < a.length; i++) diff |= a[i] ^ b[i];
  return diff === 0;
}

// 登入時記一個記號：換了網站密碼或 API_KEY，Claude 要重新連接一次。
async function passwordMark(env) {
  const key = await crypto.subtle.importKey("raw", new TextEncoder().encode(env.API_KEY || "?"), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  const sig = await crypto.subtle.sign("HMAC", key, new TextEncoder().encode(`tsl-grant:${env.SITE_PASSWORD}`));
  return [...new Uint8Array(sig)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

// 舊格式的連線：下次續期補上記號
async function stillAllowed(env, props, mark) {
  if (props?.pw) return props.pw === mark;
  const first = await env.OAUTH_KV.get(PW_KEY);
  if (!first) await env.OAUTH_KV.put(PW_KEY, mark).catch(() => {}); // 存不進去就下次再存，不要擋住連線
  return !first || first === mark;
}

// 讀網站後端（和 Cloudflare Pages 的 /api 轉送一樣帶 API_KEY）。Render 免費版睡著時要等約一分鐘。
const site = (env, path, init = {}) => fetch(env.API_ORIGIN.replace(/\/$/, "") + path, { ...init, headers: { "X-Api-Key": env.API_KEY, ...init.headers } });

async function backend(env, path, timeoutMs) {
  const signal = timeoutMs ? AbortSignal.timeout(timeoutMs) : undefined;
  const resp = await site(env, path, { signal });
  const body = await resp.text();
  if (!resp.ok) throw new Error(`網站後端錯誤（${resp.status}）：${body.slice(0, 300)}`);
  return JSON.parse(body);
}

// ---------- 每日更新：GitHub Actions 的「每日更新」 ----------

const gh = (env, path, init = {}) =>
  fetch(`${env.GITHUB_API ?? "https://api.github.com"}/repos/${env.GITHUB_REPO}${path}`, {
    ...init,
    headers: {
      authorization: `Bearer ${env.GITHUB_TOKEN}`,
      accept: "application/vnd.github+json",
      "x-github-api-version": "2022-11-28",
      "user-agent": "tw-swing-lab-mcp",
      ...(init.body ? { "content-type": "application/json" } : {}),
    },
  });

const github = {
  async start(env, args) {
    const since = new Date(Date.now() - 5000).toISOString();
    // 「每日更新」的 force 預設是 true；連接器只在要求時才強制重跑
    const inputs = { force: args.force ? "true" : "false", ...(args.date ? { date: args.date } : {}) };
    const resp = await gh(env, "/actions/workflows/daily.yml/dispatches", { method: "POST", body: JSON.stringify({ ref: "main", inputs, return_run_details: true }) }); // 要求了才會回這次的編號
    if (resp.status !== 204 && resp.status !== 200) throw new Error(`GitHub 每日更新啟動失敗（${resp.status}）：${(await resp.text()).slice(0, 300)}`);
    const data = resp.status === 200 ? await resp.json().catch(() => ({})) : {};
    return { runner: "github", id: data.workflow_run_id ?? null, since, date: args.date ?? null };
  },
  async status(env, job) {
    // 知道編號就只看那一次；不知道就找按下去之後最早的一次（後面的可能是保險或鬧鐘按的）
    const since = encodeURIComponent(`>=${job.since.slice(0, 19)}Z`);
    const resp = await gh(env, job.id ? `/actions/runs/${job.id}` : `/actions/workflows/daily.yml/runs?event=workflow_dispatch&per_page=100&created=${since}`);
    if (job.id && resp.status === 404) return { status: "queued", finished: false, ok: false };
    if (!resp.ok) throw new Error(`GitHub 執行狀態讀取失敗（${resp.status}）`);
    const body = await resp.json();
    const run = job.id ? body : (body.workflow_runs ?? []).at(-1);
    if (!run) return { status: "queued", finished: false, ok: false };
    job.id = run.id;
    const finished = run.status === "completed";
    return { status: finished ? run.conclusion : run.status, finished, ok: run.conclusion === "success", startedAt: run.run_started_at, finishedAt: finished ? run.updated_at : null, url: run.html_url };
  },
};

const todayTaipei = () => new Date(Date.now() + 8 * 3600 * 1000).toISOString().slice(0, 10);

async function freshnessSummary(env) {
  try {
    const f = await backend(env, "/api/freshness");
    return { last_run: f.last_run ?? null, prices: f.datasets?.prices ?? null, complete: f.complete ?? null, missing_days: f.missing_days ?? [], incomplete_days: f.incomplete_days ?? [], notes: f.notes ?? [] };
  } catch (e) {
    return { error: String(e.message ?? e) };
  }
}

// ---------- MCP 工具 ----------

const READ = { readOnlyHint: true }; // Claude 的設定頁照這個把「只能看」和「會改」的分開

function createServer() {
  const env = workerEnv;
  const areas = opened(getMcpAuthContext()?.props);
  const server = new McpServer({ name: "tw-swing-lab", version: "1.1.0" }, areas.length ? { instructions: RULES } : undefined);
  if (areas.length) registerRecord(server, areas, (path, init) => site(env, path, init));
  if (GROUPS.includes("look")) registerLook(server, areas, (path) => site(env, path));

  server.registerTool(
    "get_today",
    { annotations: READ, description: "台股每日買點網站今天的大盤強弱、建議持股比例和今日候選股（資料庫最新一個交易日）；也含使用者的持股代號和報酬率（策略目前的狀態）。唯讀。" },
    async () => {
      try { return text(await backend(env, "/api/today")); } catch (e) { return fail(String(e.message ?? e)); }
    },
  );

  server.registerTool(
    "get_todays_picks",
    {
      annotations: READ,
      description:
        "網站依策略條件選出的今日候選股（最多 5 檔），給盤前信用。唯讀，不含持股。" +
        "只有 status 是 ok 時 picks 才有股票；no_picks＝沒有符合的，closed＝今天休市，stale＝資料過期，" +
        "incomplete＝資料沒收齊，unavailable＝後端還在醒來或讀不到（等 30 秒再叫一次，最多 3 次）。" +
        "for_date 是名單要用的交易日，data_date 是用哪天的收盤算的。",
    },
    async () => {
      try {
        const [today, freshness] = await Promise.all([backend(env, "/api/today", 45000), backend(env, "/api/freshness", 45000)]);
        return text(buildPicks(today, freshness));
      } catch (e) {
        return text(unavailable(`網站後端連線失敗：${String(e.message ?? e)}`));
      }
    },
  );

  server.registerTool(
    "get_data_freshness",
    { annotations: READ, description: "網站資料更新到哪一天：行情、法人、月營收、籌碼各到哪天，最後一次每日更新的時間，還有沒補齊的日期。唯讀。" },
    async () => {
      try { return text(await backend(env, "/api/freshness")); } catch (e) { return fail(String(e.message ?? e)); }
    },
  );

  server.registerTool(
    "list_holdings",
    { annotations: READ, description: "目前的持股（網站「持股」頁的內容）和賣出提醒。唯讀。" },
    async () => {
      try { return text(await backend(env, "/api/holdings")); } catch (e) { return fail(String(e.message ?? e)); }
    },
  );

  server.registerTool(
    "run_daily_update",
    {
      description:
        "開始每日更新：抓當天收盤資料、計算大盤強弱和候選股、更新模擬帳戶，存入網站的資料庫；前面漏掉的交易日會先補。" +
        "在 GitHub Actions 跑，要幾分鐘，開始後用 get_update_status 等結果。同一時間只會有一個在跑；今天的資料已經完整時不加 force 不會重跑。",
      inputSchema: {
        date: z.string().regex(DATE).optional().describe("指定日期 YYYY-MM-DD；不填＝今天（台北時間）"),
        force: z.boolean().optional().describe("今天的資料已經完整也重跑一次"),
      },
    },
    async ({ date, force }) => {
      const runner = github;
      try {
        const last = await env.OAUTH_KV.get(JOB_KEY, "json");
        if (last && last.startedAt && Date.now() - Date.parse(last.startedAt) < 90 * 60 * 1000) {
          const s = await runner.status(env, last);
          if (!s.finished) return text({ already_running: true, job: last, ...s });
        }
        if (!date && !force) {
          const f = await freshnessSummary(env);
          const day = f.last_run?.date;
          // 後面的步驟有錯時 complete 是 false，要重跑；沒有這個值（舊資料）就當不知道，照原本的看
          if (day === todayTaipei() && f.last_run.complete !== false && !(f.incomplete_days ?? []).length) return text({ already_done: true, freshness: f });
        }
        const job = { ...(await runner.start(env, { date, force })), startedAt: new Date().toISOString() };
        await env.OAUTH_KV.put(JOB_KEY, JSON.stringify(job), { expirationTtl: 7 * 24 * 3600 });
        return text({ started: true, job, next: "用 get_update_status（可帶 wait_seconds）等它跑完" });
      } catch (e) {
        return fail(String(e.message ?? e));
      }
    },
  );

  server.registerTool(
    "get_update_status",
    {
      annotations: READ,
      description: "最近一次每日更新跑到哪裡。wait_seconds 給 1～50 時會在這段時間內每 10 秒看一次，跑完就馬上回。跑完時一起附上資料更新到哪天。",
      inputSchema: { wait_seconds: z.number().int().min(0).max(50).optional() },
    },
    async ({ wait_seconds }) => {
      const runner = github;
      try {
        const job = await env.OAUTH_KV.get(JOB_KEY, "json");
        if (!job) return text({ status: "none", message: "尚未透過連接器執行過每日更新" });
        const deadline = Date.now() + (wait_seconds ?? 0) * 1000;
        let s = await runner.status(env, job);
        while (!s.finished && Date.now() + 10000 <= deadline) {
          await sleep(10000);
          s = await runner.status(env, job);
        }
        if (job.runner === "github" && job.id) await env.OAUTH_KV.put(JOB_KEY, JSON.stringify(job), { expirationTtl: 7 * 24 * 3600 });
        const result = { job, ...s };
        if (s.finished) result.freshness = await freshnessSummary(env);
        return text(result);
      } catch (e) {
        return fail(String(e.message ?? e));
      }
    },
  );

  return server;
}

const mcpHandler = createMcpHandler(createServer);

// ---------- 登入頁（/authorize）：輸入網站密碼後同意連接 ----------

const LABEL = {
  holdings: `持股：買進、賣出、調整股數和均價、現金股利、股票股利${GROUPS.includes("split") ? "、股票分割、從其他券商匯入" : ""}${GROUPS.includes("watch") ? "、停損價、自選股" : ""}${GROUPS.includes("look") ? "。也可查詢已實現損益" : ""}`,
  money: `各銀行的現金和信貸、薪資收入和每月支出。勾選後，Claude 可查詢各銀行的金額，記錄收支時也可看到原本的數字，修改時會顯示在你和 Claude 的對話中${GROUPS.includes("look") ? "，也可查詢淨資產走勢" : ""}`,
};

function loginPage({ clientName, clientDomain, redirectHost, loopback, handle, message, record = [] }) {
  const who = clientName ? `<p><strong>${escape(clientName)}</strong>${clientDomain ? `（${escape(clientDomain)}）` : "（名稱由對方提供，未經驗證）"}要求連接台股每日買點。</p>` : "";
  const where = redirectHost ? `<p>授權資訊將傳送至 <strong>${escape(redirectHost)}</strong>。</p>` : "";
  const local = loopback ? "<p><strong>授權資訊將傳送至你電腦上的程式。</strong>請確認是你自己在那個程式按下連接，再繼續。</p>" : "";
  return `<!doctype html><html lang="zh-Hant"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex"><title>連接台股每日買點</title>
<style>body{font-family:system-ui,-apple-system,"Noto Sans TC",sans-serif;max-width:420px;margin:40px auto;padding:0 16px;color:#222}
input[type=password]{width:100%;box-sizing:border-box;padding:10px;font-size:16px;border:1px solid #ccc;border-radius:8px}
button{margin-top:12px;padding:10px 16px;font-size:16px;border:0;border-radius:8px;background:#1d4ed8;color:#fff}
button.no{background:#e5e7eb;color:#222;margin-left:8px}.err{color:#c0392b}
fieldset{border:1px solid #ccc;border-radius:8px;margin:14px 0 0;padding:8px 12px}label{display:flex;gap:8px;margin:8px 0;align-items:flex-start}
input[type=checkbox]{width:20px;height:20px;flex:none;margin:2px 0 0}.note{color:#555;font-size:14px;margin:4px 0}</style></head><body>
<h1>連接台股每日買點</h1>${who}${where}${local}
<p>連接後可查詢大盤強弱、${GROUPS.includes("look") ? "個股、模擬帳戶、" : ""}持股，並執行每日更新。</p>
<form method="post"><input type="hidden" name="handle" value="${escape(handle)}">
<input type="password" name="password" placeholder="網站密碼" autocomplete="current-password" required autofocus>
${message ? `<p class="err">${escape(message)}</p>` : ""}
<fieldset><legend>語音記帳權限</legend>${AREAS.map((a) => `<label><input type="checkbox" name="record" value="${a}"${record.includes(a) ? " checked" : ""}>${LABEL[a]}</label>`).join("")}
<p class="note">未勾選時，只能查看持股，不能修改。勾選後，Claude 只能建立待確認的紀錄，你在網站上按「確認」才會儲存。</p></fieldset>
<button name="decision" value="approve">允許</button><button class="no" name="decision" value="deny" formnovalidate>取消</button>
<p class="note" id="busy" hidden>連接中，請稍候，不要重複按。</p></form>
<script>
// 送出去要一兩秒：這時再按一次，第二次會把已經成功的第一次蓋掉。送出後就不收第二次；按上一頁回來時恢復
const f = document.forms[0], busy = document.getElementById("busy");
f.addEventListener("submit", (e) => { if (f.dataset.sent) e.preventDefault(); else { f.dataset.sent = 1; busy.hidden = false; } });
addEventListener("pageshow", () => { delete f.dataset.sent; busy.hidden = true; });
</script></body></html>`;
}

const html = (body, headers = new Headers(), status = 200) => {
  headers.set("content-type", "text/html; charset=utf-8");
  headers.set("cache-control", "no-store");
  return new Response(body, { status, headers });
};

const guard = loginGuard();

// 剛送出的登入：handle → { cookie, done, at }。連按兩下時瀏覽器只看第二次的結果，第一次卻已經把這一頁用掉了：
// 兩次給同一個結果，不要說「用過了」。只記在這個 Worker 的記憶體裡一分鐘；找不到就在原頁換一張新的。
const sent = new Map();
const cookieOf = (request) => request.headers.get("cookie") || "";

async function consentPage(oauth, request, more = {}, status = 200) {
  const authRequest = await oauth.parseAuthRequest(request);
  const d = await oauth.describeConsent(authRequest);
  const consent = await oauth.beginConsent(authRequest);
  return html(loginPage({ clientName: d.clientName, clientDomain: d.clientDomain, redirectHost: d.redirectHost, loopback: d.redirectIsLoopback, handle: consent.handle, ...more }), consent.headers, status);
}

async function finish(oauth, request, env, handle, record) {
  const approved = await oauth.approveConsent(request, handle, { scope: [SCOPE] });
  const { redirectTo } = await oauth.completeAuthorization({
    request: approved.request,
    userId: "owner",
    metadata: {},
    scope: [SCOPE],
    props: { userId: "owner", pw: await passwordMark(env), record },
    revokeExistingGrants: true, // 重新連接以這次勾的為準，舊的那條（可能有勾）不留
  });
  approved.headers.set("location", redirectTo);
  return approved.headers;
}

// 等的是另一次送出的結果：太久沒好就當作沒有，換一張新的
const soon = (p) => Promise.race([p, sleep(20e3).then(() => { throw new AuthorizationError("invalid_request", { description: "timeout" }); })]);

const authHandler = {
  async fetch(request, env, ctx) {
    const url = new URL(request.url);
    if (url.pathname !== "/authorize") return new Response("tw-swing-lab MCP：連接網址為 /mcp", { status: 404 });
    const oauth = env.OAUTH_PROVIDER;
    try {
      if (request.method === "GET") {
        return await consentPage(oauth, request);
      }
      if (request.method === "POST") {
        const form = await request.formData();
        const handle = String(form.get("handle") || "");
        if (form.get("decision") !== "approve") {
          const denied = await oauth.denyConsent(request, handle);
          return new Response(null, { status: 302, headers: denied.headers });
        }
        const record = AREAS.filter((a) => form.getAll("record").includes(a));
        const ip = request.headers.get("cf-connecting-ip");
        if (!guard.take(ip)) return html("<p>嘗試次數過多。請等 15 分鐘或更換網路，再回到 Claude 重新連接。</p>", new Headers(), 429);
        if (!(await passwordOk(String(form.get("password") || ""), env.SITE_PASSWORD))) {
          await sleep(1500); // 拖慢亂猜
          return html(loginPage({ handle, record, message: "密碼錯誤，請重新輸入。" }), new Headers(), 401);
        }
        guard.clear(ip);
        for (const [k, x] of sent) if (Date.now() - x.at > 60e3) sent.delete(k);
        const cookie = cookieOf(request);
        let x = sent.get(handle);
        if (!x || !cookie || x.cookie !== cookie) {
          x = { cookie, at: Date.now(), done: finish(oauth, request, env, handle, record) };
          if (cookie) sent.set(handle, x);
          ctx.waitUntil(x.done.catch(() => {})); // 第二次按下去時，瀏覽器會把第一次斷掉：還是要做完
        }
        try {
          return new Response(null, { status: 302, headers: new Headers(await soon(x.done)) });
        } catch (error) {
          if (sent.get(handle) === x) sent.delete(handle);
          if (!(error instanceof AuthorizationError) || error.redirectTo) throw error;
          // 過期、用過、換了瀏覽器：網址裡還有這次連接的資料，在原頁換一張新的，不用回 Claude 重來
          return await consentPage(oauth, new Request(request.url), { record, message: "這個頁面已過期或已經用過，已換成新的。請再輸入一次密碼，按「允許」。" }, 400);
        }
      }
      return new Response(null, { status: 405 });
    } catch (error) {
      if (error instanceof AuthorizationError && error.redirectTo) return Response.redirect(error.redirectTo, 302);
      if (error instanceof AuthorizationError) return html(`<p>連接未完成。請關閉此頁，回到 Claude 重新連接。</p><p><small>${escape(error.description || "")}</small></p>`, new Headers(), 400);
      throw error;
    }
  },
};

export default new OAuthProvider({
  apiRoute: "/mcp",
  apiHandler: {
    async fetch(request, env, ctx) {
      if (!(await stillAllowed(env, ctx.props, await passwordMark(env)))) {
        const u = new URL(env.MCP_RESOURCE);
        return Response.json({ error: "invalid_token" }, {
          status: 401,
          headers: { "cache-control": "no-store", "www-authenticate": `Bearer realm="OAuth", error="invalid_token", resource_metadata="${u.origin}/.well-known/oauth-protected-resource${u.pathname}"` },
        });
      }
      return mcpHandler(request, env, ctx);
    },
  },
  defaultHandler: authHandler,
  authorizeEndpoint: "/authorize",
  tokenEndpoint: "/oauth/token",
  clientRegistrationEndpoint: "/oauth/register",
  scopesSupported: [SCOPE],
  requiredScopes: [SCOPE],
  resourceMetadata: { resource: workerEnv.MCP_RESOURCE, authorization_servers: [new URL(workerEnv.MCP_RESOURCE).origin] },
  clientIdMetadataDocumentEnabled: true,
  // 有在用就不會到期：每次續期從那天再算 60 天
  refreshTokenIdleTTL: 60 * 24 * 3600,
  async tokenExchangeCallback({ props, env }) {
    const mark = await passwordMark(env);
    if (!(await stillAllowed(env, props, mark))) throw new OAuthError("invalid_grant", { description: "網站密碼已變更，請重新連接" });
    return props.pw ? undefined : { newProps: { ...props, pw: mark } };
  },
});
