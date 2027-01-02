// 12/24 夜裡的修正（今天頁、模擬帳戶、網站外殼）
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const read = (p) => readFileSync(new URL(`../src/${p}`, import.meta.url), "utf-8");
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// 假的瀏覽器環境：只有 api.js、settings.js 用到的那幾樣
const store = new Map();
globalThis.localStorage = { getItem: (k) => (store.has(k) ? store.get(k) : null), setItem: (k, v) => store.set(k, String(v)), removeItem: (k) => store.delete(k) };
globalThis.window = new EventTarget();
globalThis.window.location = { reload() {} };
let answer = () => { throw new TypeError("Failed to fetch"); };
let calls = [];
globalThis.fetch = async (url, o = {}) => { calls.push([o.method || "GET", url, o.body && JSON.parse(o.body)]); return answer(url.replace("/api", ""), o); };
const json = (x, init) => new Response(JSON.stringify(x), { headers: { "content-type": "application/json" }, ...init });
const down = () => new Response("<html>bad gateway</html>", { status: 502 });

test("模擬帳戶：same_as 全空（規則轉成 00631L 那天）每一列照樣算得出來", async () => {
  const { accountRows, ledgerNoteOf } = await import("../src/paper.js");
  const accs = ["half", "all", "early", "stocks"].map((id, i) => ({ id, capital: 100, equity: 101 + i, return: 0.01 + i / 100, same_as: null }));
  const rows = accountRows([{ id: "hold0050", benchmark: true, capital: 100, equity: 100, return: 0, same_as: null }, ...accs]);
  assert.deepEqual(rows.map((r) => r.id), ["half", "all", "early", "stocks", "hold0050"]);
  assert.deepEqual([rows[0].pnl, rows[0].vs, rows[4].vs], [1, 0.01, null]);
  assert.deepEqual(accountRows(undefined), []);
  assert.equal(accountRows([{ id: "half" }])[0].vs, null);
  // 一次補算的帳戶不顯示「舊程式算的，少算股利」（兩句互相打架）
  const ledger = { text: "12/16 起換成修正後的算法和成本；10/1 到 12/16 前那段是舊程式算的，少算股利。", changes: [] };
  const t = ledgerNoteOf({ backfill: { from: "2026-10-01", to: "2026-12-16" }, ledger });
  assert.match(t, /^10\/1～12\/16 是事後補算，用還原股價計算（已含股利）/);
  assert.doesNotMatch(t, /舊程式|舊版程式|少算股利|未計入股利|沒有算進股利/);
  assert.match(ledgerNoteOf({ backfill: { from: "2026-10-01", to: "2026-12-16" }, ledger: { changes: ["2027-03-02"] } }), /3\/2 改過設定/);
  assert.equal(ledgerNoteOf({ ledger }), ledger.text);
  assert.equal(ledgerNoteOf(undefined), "");
});

test("投入金額：共＋剩＝投入的錢", async () => {
  const { investPlans } = await import("../src/invest.js");
  for (const b of [10000, 50000, 100000, 300000, 1234567]) {
    for (const x of investPlans(b, { px: { "0050": 95.8, "00631L": 22.03 }, target: "00631L" })) assert.equal(Math.round(x.spent) + x.left, b);
  }
});

test("下單步驟：沒有「照網站新的卡片再下單」", async () => {
  const { buySteps } = await import("../src/orders.js");
  const t = buySteps({ id: "0050", shares: 1500, close: 95.8, etf: true, day: "下一個交易日" }).join("");
  assert.match(t, /當天沒成交，委託單會自動取消/);
  assert.doesNotMatch(t, /網站新的卡片|再下單/);
});

test("分頁、導覽、打錯網址", () => {
  assert.match(read("App.vue"), /on: route\.path\.startsWith\(stockOf\(market\.cur\)\)/);
  assert.match(read("main.js"), /\{ path: "\/:other\(\.\*\)\*", redirect: "\/" \}/);
  assert.doesNotMatch(read("pwa.js"), /position:fixed/);
  assert.doesNotMatch(read("components/PushCard.vue"), /燈號/);
  assert.doesNotMatch(read("views/TodayView.vue"), /規則版本|待你確認|r\.pnl/);
});

test("連不上：說人話；4xx 的說明照伺服器的", async () => {
  const { api } = await import("../src/api.js");
  const say = (p = "/x") => api.get(p).then(() => "", (e) => `${e.message}|${e.status}`);
  assert.equal(await say(), "無法連線|0");
  answer = down; assert.equal(await say(), "網站沒有回應，請稍後再試|502");
  answer = () => new Response("Internal Server Error", { status: 500 }); assert.equal(await say(), "網站沒有回應，請稍後再試|500");
  answer = () => json({ detail: "這台裝置沒收到" }, { status: 502 }); assert.equal(await say(), "這台裝置沒收到|502");
  answer = () => json({ detail: "查無此股票" }, { status: 404 }); assert.equal(await say(), "查無此股票|404");
  answer = () => json({ detail: [{ loc: ["body", "shares"], msg: "太多" }] }, { status: 422 }); assert.equal(await say(), "太多|422");
  answer = () => new Response("", { status: 200 }); assert.equal(await say(), "網站沒有回應，請稍後再試|200");
});

test("後端擋下來：只顯示中文，不出現欄位名、英文、Value error；沒有中文就說輸入內容有誤", async () => {
  const { api } = await import("../src/api.js");
  const say = (detail, status = 422) => { answer = () => json({ detail }, { status }); return api.put("/x", {}).then(() => "", (e) => `${e.message}|${e.status}`); };
  const long = { loc: ["body", "lists", 0, "ids"], msg: "List should have at most 200 items after validation, not 201" };
  const same = { loc: ["body", "lists"], msg: "Value error, 群組名稱不可重複" };
  assert.equal(await say([long]), "輸入內容有誤，請檢查後再試|422");
  assert.equal(await say("bad body", 400), "輸入內容有誤，請檢查後再試|400");
  assert.equal(await say([same]), "群組名稱不可重複|422");
  assert.equal(await say([same, long, same]), "群組名稱不可重複|422");
  assert.equal(await say("查無此股票", 404), "查無此股票|404");
  assert.equal(await say("Not Found", 404), "發生錯誤（404）|404"); // 不是他打錯：不說輸入有誤
});

test("連不上時先給上次的數字，提示留著；再試一次抓到了才通知重畫", async () => {
  const { api, forgetOld, live, retryOld } = await import("../src/api.js");
  let fresh = 0;
  window.addEventListener("api-fresh", () => { fresh += 1; });
  answer = () => json({ n: 1 });
  assert.deepEqual(await api.get("/paper"), { n: 1 });
  assert.equal(live.failed, false);
  answer = down;
  assert.deepEqual(await api.get("/paper"), { n: 1 }); // 以前整頁換成 502
  assert.equal(live.failed, true);
  assert.ok(Date.now() - live.savedAt < 5000);
  retryOld(); assert.equal(live.waking, true);
  await sleep(20);
  assert.deepEqual([live.waking, live.failed, fresh], [false, true, 0]);
  answer = () => json({ n: 2 });
  retryOld(); await sleep(20);
  assert.deepEqual([live.waking, live.failed, live.savedAt, fresh], [false, false, null, 1]);
  // 沒存過的照樣丟錯；500 是那個請求自己的問題，不拿舊的頂
  answer = down; await assert.rejects(api.get("/exposure"));
  answer = () => new Response("x", { status: 500 }); await assert.rejects(api.get("/paper"));
  // service worker 拿存過的來頂（x-offline）：一樣留著提示，時間是那份的時間，也不當成新的存起來
  const at = Date.parse("2026-12-16T13:30:00Z");
  answer = () => json({ n: 0 }, { headers: { "content-type": "application/json", "x-offline": "1", date: new Date(at).toUTCString() } });
  assert.deepEqual(await api.get("/paper"), { n: 0 });
  assert.deepEqual([live.failed, live.savedAt], [true, at]);
  assert.equal(JSON.parse(store.get("api:/paper")).data.n, 2);
  forgetOld(); assert.equal(live.failed, false);
});

test("改過持股之後，改之前存的那份不能再拿來頂（賣出紀錄也是）", async () => {
  const { api, live } = await import("../src/api.js");
  answer = () => json([{ id: 1, shares: 3000 }]);
  await api.get("/holdings"); await api.get("/trades");
  await sleep(5);
  answer = () => json({ ok: true }); await api.put("/holdings/1", { shares: 10 });
  answer = down;
  await assert.rejects(api.get("/holdings")); await assert.rejects(api.get("/trades"));
  assert.equal(live.failed, false);
});

test("設定存失敗：重新整理後補送、只送這台改的；saveNow 說得出有沒有存到", async () => {
  const srv = { capital: 500000, fee_discount: 0.6, plan: "half", holdings_done: false, stage4: true };
  const server = (path, o) => {
    if (path !== "/settings") return json({});
    if (o.method === "PUT") Object.assign(srv, JSON.parse(o.body));
    return json({ ...srv, _stored: Object.keys(srv) });
  };
  store.clear();
  answer = server;
  const a = await import("../src/settings.js?a");
  assert.equal(a.settings.known, false);
  await a.loadSettings();
  assert.deepEqual([a.settings.capital, a.settings.known], [500000, true]);
  await sleep(1);
  answer = (p, o) => (o.method === "PUT" ? down() : server(p, o));
  a.settings.capital = 777000;
  assert.equal(await a.saveNow(), false);
  assert.deepEqual([a.settings.unsaved, a.settings.error], [true, "網站沒有回應，請稍後再試"]);
  // 別台這時改了折扣；這台重新整理（重新載入 settings.js）
  srv.fee_discount = 0.28;
  answer = server; calls = [];
  const b = await import("../src/settings.js?b");
  assert.deepEqual([b.settings.capital, b.settings.unsaved, b.settings.known], [777000, true, true]);
  await b.loadSettings();
  assert.equal(b.settings.capital, 777000);
  assert.equal(await b.saveNow(), true);
  assert.deepEqual([srv.capital, srv.fee_discount, b.settings.unsaved, store.has("settings_unsaved")], [777000, 0.28, false, false]);
  // 還沒讀到網站就改一欄：只算那一欄
  answer = (p, o) => (o.method === "PUT" ? down() : server(p, o));
  srv.capital = 1; srv.holdings_done = false;
  const c = await import("../src/settings.js?c");
  c.settings.holdings_done = true;
  assert.equal(await c.saveNow(), false);
  assert.deepEqual(JSON.parse(store.get("settings_unsaved")), ["holdings_done"]);
  assert.equal(c.settings.capital, 1);
  // 網站不收的值（4xx）不留到下次打開
  answer = (p, o) => (o.method === "PUT" ? json({ detail: "不行" }, { status: 422 }) : server(p, o));
  assert.equal(await c.saveNow(), false);
  assert.equal(store.has("settings_unsaved"), false);
  assert.deepEqual([a.normDiscount(0.6), a.normDiscount(60), a.normDiscount(6), a.normDiscount(2.8)], [0.6, 0.6, 0.6, 0.28]);
});

test("讀不到持股：不說「今天沒有提醒」", async () => {
  const src = read("todo.js");
  assert.match(src, /settings\.holdings_done !== true && \(h\.status !== "fulfilled" \|\| !settings\.known\)\) return null/);
});
