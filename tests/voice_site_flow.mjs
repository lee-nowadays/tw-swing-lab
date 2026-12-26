// 連接器、後端、網頁接在一起的流程（test_voice_site.py 叫的，自己跑不起來）。照順序，前一步留下的資料下一步接著用。
import { after, before, test } from "node:test";
import assert from "node:assert/strict";
import { build, start, taipei } from "../mcp/test/local-worker.js";

const SITE = process.env.SITE, DAY = "2026-01-05", PW = "alpha-old", BOTH = ["holdings", "money"];
// 網頁的 /api/… 照 Cloudflare Pages 那樣轉給後端、帶上密碼。要在載入網頁程式之前換好
const real = globalThis.fetch;
globalThis.fetch = (url, o = {}) => (String(url).startsWith("/api") ? real(SITE + url, { ...o, headers: { ...o.headers, "x-api-key": "k" } }) : real(url, o));
// 網頁程式一載入就會用到的瀏覽器東西
const kept = new Map();
globalThis.localStorage = { get length() { return kept.size; }, key: (i) => [...kept.keys()][i] ?? null, getItem: (k) => kept.get(k) ?? null,
  setItem: (k, v) => kept.set(k, String(v)), removeItem: (k) => kept.delete(k) };
globalThis.window = Object.assign(new EventTarget(), { location: { reload() { throw new Error("網頁被登出了"); } } });

let w, at, old, page;
const call = (name, args) => w.call(at, name, args);
const prepare = async (...changes) => { const p = await call("prepare_record", { changes }); assert.equal(p.saved, false); return p; };
const press = (id) => page.say.writeIt(id); // 在網站上按「寫進去」：網頁自己的程式，不經過連接器
async function say(...changes) { // 講一次、在網站上看到同一份、按下去
  const p = await prepare(...changes);
  assert.ok(p.id, p.error);
  const w = await page.say.getWaiting();
  assert.deepEqual([w.id, w.changes], [p.id, p.changes]);
  const r = await press(w.id);
  assert.deepEqual([r.saved, r.changes], [true, p.changes]);
  const { latest } = await call("list_records");
  assert.deepEqual([latest.id, latest.state], [p.id, "寫好了"]); // 他說按好了，Claude 這樣看有沒有寫進去
  return r.id;
}
async function undo(id) {
  assert.equal((await press((await call("prepare_undo", { id })).id)).saved, true);
}
// 打開網站看到的：資產頁的總數、風險線、今天頁的提醒、淨資產那張圖今天這一筆
async function look() {
  const { api, store, wealth, todo } = page, today = taipei();
  const [holdings, data, t] = [await api.api.getNow("/holdings"), await store.getMoney(true), await api.api.getNow("/today")];
  const x = wealth.wealth(holdings, data);
  await store.noteDay(holdings, data);
  const log = await store.getLog();
  return { x, data, holdings, today: log.find((d) => d.day === today) ?? null, lines: Object.fromEntries(wealth.lines(x, data.lines, wealth.planLines(t.core.target, false, x.owes)).map((l) => [l.key, l.state])),
    alerts: todo.riskTodos(holdings, data, t).map((a) => a.key), ask: wealth.askText(data) };
}

before(async () => {
  const script = await build();
  const before = await build((s) => s.replace("passwordMark(env), record }", "passwordMark(env) }"));
  w = await start({ script: before, site: SITE });
  old = await w.connect(PW); // 這次上線以前就連上的
  await w.redeploy(script);
  at = (await w.connect(PW, "203.0.113.5", BOTH)).access_token;
  const [api, store, wealth, todo, say] = await Promise.all(["api", "moneystore", "wealth", "todo", "say"].map((f) => import(`../frontend/src/${f}.js`)));
  page = { api, store, wealth, todo, say };
});
after(() => w?.stop());

test("以前就連上的：照樣讀得到持倉，沒有記帳的工具，也看不到金額", async () => {
  const names = (await w.tools(old.access_token)).map((t) => t.name);
  assert.ok(names.includes("list_holdings") && !names.some((n) => /record|undo|sold|worth/.test(n)));
  assert.deepEqual(await w.call(old.access_token, "list_holdings"), []);
  const r = await w.raw(old.access_token, "prepare_record", { changes: [{ kind: "cash", bank: "甲", amount: 1 }] });
  assert.ok(r.error || r.result.isError);
});

test("Claude 自己寫不進去：沒有確認的工具，硬叫、講得再像也不行", async () => {
  const p = await prepare({ kind: "cash", bank: "騙人銀行", amount: 1, new: true });
  assert.ok(!(await w.tools(at)).some((t) => /confirm/.test(t.name)));
  for (const args of [{ id: p.id }, { code: String(p.id) }]) {
    const r = await w.raw(at, "confirm_record", args);
    assert.ok(r.error || r.result.isError);
  }
  assert.equal((await page.store.getMoney(true)).cash, null);
  await page.say.dropIt(p.id); // 他在網站上按「不要」
  assert.equal(await page.say.getWaiting(), null);
  assert.match((await call("list_records")).latest.state, /按了「不要」，沒有寫/);
  await assert.rejects(press(p.id), /作廢/);
});

test("從零開始用講的登記：資產頁和今天頁的數字都對", async () => {
  await say({ kind: "have", stock: "0050", shares: 1000, price: 80, date: "2025-12-01" }, { kind: "cash", bank: "甲銀行", amount: 100000, new: true },
    { kind: "cash", bank: "乙銀行", ccy: "USD", amount: 1000, new: true }, { kind: "loan", bank: "丙銀行", amount: 60000, rate: 3, monthly: 5000, end: "2029-05", new: true });
  const s = await look();
  assert.deepEqual([s.x.tw, s.x.cash, s.x.debt, s.x.net, s.x.exposure], [100000, 130000, 60000, 170000, 100000]);
  assert.deepEqual(s.lines, { exposure_max: "ok", cash_min: "unset", months_min: "ok" }); // 照策略訂的：現在保守，上限 100%
  assert.deepEqual([s.alerts, s.ask], [[], ""]);
  assert.deepEqual([s.today.tw, s.today.cash, s.today.debt, s.today.exposure], [100000, 130000, 60000, 100000]);
});

test("用講的買正二、同時扣現金：曝險、提醒、今天那一筆都跟著變；復原後兩邊一樣", async () => {
  const was = await look();
  const id = await say({ kind: "buy", stock: "00631L", shares: 1000, price: 50, date: taipei() },
    { kind: "cash", bank: "甲", delta: -50000 });
  const s = await look();
  assert.deepEqual([s.x.tw, s.x.cash, s.x.net, s.x.exposure], [150000, 80000, 170000, 200000]);
  assert.equal(s.lines.exposure_max, "over"); // 117.6%
  assert.deepEqual(s.alerts, ["line-exposure_max", "rule-off"]); // 規則現在拿 0050
  assert.equal(s.ask, ""); // 現金一起改了，不會再問
  assert.deepEqual([s.today.tw, s.today.cash, s.today.exposure], [150000, 80000, 200000]);
  await undo(id);
  const back = await look();
  const plain = ({ data, ...x }) => ({ ...x, data: { ...data, rev: 0 } }); // 版本號會往前，內容要一樣
  assert.deepEqual(plain(back), plain(was));
});

test("只講買賣、沒講現金：資產頁會問，那天的總數先不記；補講是那筆的錢才不問", async () => {
  // 把現金改成比較早填的（買賣日期比填現金早的不用問）
  const now = await page.store.getMoney(true), keep = now.cash;
  await page.store.saveMoney(now, { cash: now.cash.map((c) => ({ ...c, on: "2026-01-02" })) });
  const was = await look();
  const id = await say({ kind: "buy", stock: "9991", shares: 100, price: 20, date: DAY }); // 沒登記過的一檔
  let s = await look();
  assert.match(s.ask, /記過 9991 的買賣，現金跟著改了嗎/);
  assert.ok(s.alerts.includes("cash-ask"));
  assert.deepEqual(s.today, was.today);
  const more = await say({ kind: "buy", stock: "0050", shares: 10, price: 100, date: DAY });
  assert.match((await look()).ask, /0050、9991/);
  const other = await say({ kind: "cash", bank: "乙銀行", ccy: "USD", amount: 999 }); // 沒說是那筆的錢
  assert.match((await look()).ask, /0050、9991/);
  const paid = await say({ kind: "cash", bank: "甲銀行", delta: -3000, paid: true });
  s = await look();
  assert.equal(s.ask, "");
  assert.equal(s.today.cash, s.x.cash); // 又開始記了
  for (const x of [paid, other, more, id]) await undo(x);
  assert.equal((await look()).ask, "");
  // 不用講的，在網頁上按「現金改好了」也一樣
  const again = await say({ kind: "buy", stock: "9991", shares: 100, price: 20, date: DAY });
  await page.store.settleCash((await page.store.getMoney(true)).unsettled);
  assert.equal((await look()).ask, "");
  await undo(again);
  await page.store.saveMoney(await page.store.getMoney(true), { cash: keep });
});

test("用講的賣掉一部分、改信貸：網站的股數、賣出紀錄、夠付幾個月都對", async () => {
  const id = await say({ kind: "sell", stock: "0050", shares: 400, price: 100, date: DAY }, { kind: "cash", bank: "甲銀行", delta: 40000 },
    { kind: "loan", bank: "丙", amount: 200000, monthly: 40000 });
  const s = await look(), trades = await page.api.api.getNow("/trades");
  assert.deepEqual([s.holdings[0].shares, s.x.cash, s.x.debt, s.x.months], [600, 170000, 200000, 4.25]);
  assert.equal(s.lines.months_min, "over");
  assert.equal(trades.length, 1);
  await undo(id);
  assert.equal((await page.api.api.getNow("/trades")).length, 0);
});

test("停損價、自選股、分割、轉入：按了網站才有，復原回原樣", async () => {
  const { api } = page.api, lists = () => api.getNow("/watchlists").then((r) => r.lists), was = await look(), watching = await lists();
  const id = await say({ kind: "split", stock: "0050", ratio: 2, date: DAY }, { kind: "transfer_in", stock: "9991", shares: 30, price: 20, date: DAY },
    { kind: "stop", stock: "五零", price: 40 }, { kind: "watch", stock: "正二" });
  const s = await look(), h = Object.fromEntries(s.holdings.map((x) => [x.stock_id, x]));
  assert.deepEqual([h["0050"].shares, h["0050"].stop, h["9991"].shares], [2000, 40, 30]);
  assert.ok((await lists())[0].ids.includes("00631L"));
  assert.equal(s.ask, ""); // 分割、轉入沒有錢進出
  await undo(id);
  assert.deepEqual([(await look()).holdings, await lists()], [was.holdings, watching]);
});

test("查數字：和網站上的一樣，不會改到東西", async () => {
  const s = await look(), x = await call("get_stock", { q: "五零" }), worth = await call("get_net_worth");
  assert.deepEqual([x.stock, x.close], ["0050 元大台灣50", 100]);
  assert.equal(worth.latest.net, Math.round(s.x.net));
  assert.equal((await call("get_sold")).count, 0);
  assert.match((await call("get_paper_accounts")).note, /假錢/);
  const names = (await w.tools(old.access_token)).map((t) => t.name);
  assert.ok(names.includes("get_stock") && !names.includes("get_sold") && !names.includes("get_net_worth")); // 舊連線看不到自己的賺賠和資產
  assert.deepEqual((await look()).data, s.data);
});

test("準備好還沒按，網站上先改了：用講的那筆不寫，網站改的留著", async () => {
  let p = await prepare({ kind: "cash", bank: "甲銀行", amount: 1 });
  const now = await page.store.getMoney(true);
  await page.store.saveMoney(now, { cash: now.cash.map((c, i) => (i ? c : { ...c, amount: 123456 })) });
  await assert.rejects(press(p.id), /網站上的數字又變了，這次沒有寫/);
  assert.equal((await look()).data.cash[0].amount, 123456);
  p = await prepare({ kind: "buy", stock: "0050", shares: 5, price: 100, date: DAY });
  const h = (await look()).holdings[0];
  await page.api.api.put(`/holdings/${h.id}/match`, { shares: 1200, cost: 81 });
  await assert.rejects(press(p.id), /沒有寫/);
  assert.equal((await look()).holdings[0].shares, 1200);
});

test("網頁開著舊的、用講的先改了：網頁存檔會被擋，不會蓋掉", async () => {
  const stale = await page.store.getMoney(true);
  await say({ kind: "cash", bank: "乙", amount: 777 });
  await assert.rejects(page.store.saveMoney(stale, { cash: stale.cash.map((c) => ({ ...c, amount: 1 })) }), /剛改過/);
  assert.equal((await look()).data.cash[1].amount, 777);
});

test("不同家的改動不互相影響：網站改了別家之後，用講的那筆還是能確認、能復原", async () => {
  const p = await prepare({ kind: "cash", bank: "乙", amount: 888 });
  let now = await page.store.getMoney(true);
  await page.store.saveMoney(now, { cash: now.cash.map((c, i) => (i ? c : { ...c, amount: 5000 })) });
  const { id } = await press(p.id);
  now = await page.store.getMoney(true);
  assert.deepEqual(now.cash.map((c) => c.amount), [5000, 888]);
  await page.store.saveMoney(now, { cash: now.cash.map((c, i) => (i ? c : { ...c, amount: 6000 })) });
  await undo(id);
  assert.deepEqual((await page.store.getMoney(true)).cash.map((c) => c.amount), [6000, 777]);
});

test("用講的改金額，你自己改過的風險線和其他設定一個都不少", async () => {
  const now0 = await page.store.getMoney(true);
  await page.store.saveMoney(now0, { lines: { ...now0.lines, exposure_max: 90 } });
  const { cash: a, rev: r1, ...was } = await page.store.getMoney(true);
  await say({ kind: "cash", bank: "甲銀行", amount: 6001 });
  const { cash: b, rev: r2, ...now } = await page.store.getMoney(true);
  assert.deepEqual(now, was);
  assert.deepEqual(now.lines, { exposure_max: 90, cash_min: null, months_min: null }); // 沒改過的留空＝照策略
  assert.ok(r2 > r1);
});

test("同時存：網站改甲銀行、用講的改乙銀行，兩邊都要在", { skip: process.env.AT_ONCE ? false : "要 Postgres" }, async () => {
  for (let n = 1; n <= 12; n += 1) {
    const web = async () => {
      for (;;) { // 被擋就照網頁說的：重讀再存
        const now = await page.store.getMoney(true);
        try { return await page.store.saveMoney(now, { cash: now.cash.map((c, i) => (i ? c : { ...c, amount: 10000 + n })) }); }
        catch (e) { assert.equal(e.status, 409); }
      }
    };
    const { id } = await prepare({ kind: "cash", bank: "乙", amount: 1000 + n });
    const [, r] = await Promise.all([Promise.all([web(), web()]), press(id)]);
    assert.equal(r.saved, true);
    assert.deepEqual((await page.store.getMoney(true)).cash.map((c) => c.amount), [10000 + n, 1000 + n], `第 ${n} 次`);
  }
});

test("同時按好幾次：只寫一次", { skip: process.env.AT_ONCE ? false : "要 Postgres" }, async () => {
  const had = (await look()).holdings[0].shares;
  const { id } = await prepare({ kind: "buy", stock: "0050", shares: 3, price: 100, date: DAY });
  const both = await Promise.all([1, 2, 3].map(() => press(id)));
  assert.ok(both.every((r) => r.saved) && both.filter((r) => !r.already).length === 1);
  assert.equal((await look()).holdings[0].shares, had + 3);
});
