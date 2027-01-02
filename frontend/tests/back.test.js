// 手機的返回：面板開著只關面板（sheets.js）、回到原本捲到的地方（scroll.js）。用假的瀏覽紀錄，走法照 vue-router 4.6：
// 守衛說不行就自己 go 回去；go(n, false) 到的那一次不算換頁
import { test } from "node:test";
import assert from "node:assert/strict";
import { backClosesSheets, sheets, sheetsChanged } from "../src/sheets.js";
import { whenTall } from "../src/scroll.js";

const sleep = (ms) => new Promise((r) => { setTimeout(r, ms); });

function phone(first = "/today") {
  sheets.length = 0;
  const win = new EventTarget(), list = [{ url: first, state: { position: 0 } }], hear = [], before = [], after = [];
  let at = 0, route = first, quiet = false, seen = list[0].state, dialogs = [];
  win.document = { querySelectorAll: () => dialogs };
  Object.defineProperty(win, "history", { value: { get state() { return list[at].state; } } });
  const go = (n) => setTimeout(() => { // 瀏覽器晚一點才到
    if (!list[at + n]) { win.left = true; return; }
    at += n;
    const delta = list[at].state.position - seen.position;
    seen = list[at].state;
    if (quiet) quiet = false; else for (const f of hear) f(list[at].url, route, { delta });
    win.dispatchEvent(new Event("popstate"));
  }, 3);
  const history = {
    get location() { return list[at].url; },
    push(url, data = {}) { list.splice(at + 1); list.push({ url, state: { position: seen.position + 1, ...data } }); at += 1; seen = list[at].state; },
    go(n, tell = true) { if (!tell) quiet = true; go(n); },
    listen: (f) => hear.push(f),
  };
  let turn = 0;
  const run = async (url, from) => { const my = ++turn; for (const f of before) if ((await f({ fullPath: url }, { fullPath: from })) === false) return my === turn ? "no" : "late"; return my === turn ? "" : "late"; };
  const router = { options: { history }, beforeEach: (f) => before.push(f), afterEach: (f) => after.push(f),
    async push(url) { if (await run(url, route)) return; history.push(url); route = url; sheets.length = 0; for (const f of after) f(); } };
  backClosesSheets(router, win);
  history.listen(async (url, from, { delta }) => { // vue-router 自己那一個，排在後面
    const r = await run(url, from);
    if (r === "no") history.go(-delta, false);
    if (!r) { if (url !== route) sheets.length = 0; route = url; }
    for (const f of after) f();
  });
  const open = (dirty = false) => { const me = { close() { if (me.dirty) dialogs = [dialog(me)]; else me.x(); }, dirty, x() { sheets.splice(sheets.indexOf(me), 1); sheetsChanged(); } }; sheets.push(me); sheetsChanged(); return me; };
  const dialog = () => ({ click() { dialogs = []; } });
  return { router, open, win, back: () => go(-1), at: () => [route, sheets.length, at], urls: () => list.map((x) => x.url + (x.state.sheet || "")), dialogs: () => dialogs.length, reload: () => { sheets.length = 0; for (const f of after) f(); } };
}

test("面板開著按返回：只關面板；再按一次才離開", async () => {
  const p = phone(); await p.router.push("/holdings");
  p.open(); await sleep(10);
  assert.deepEqual(p.urls(), ["/today", "/holdings", "/holdings1"]);
  p.back(); await sleep(30); assert.deepEqual(p.at(), ["/holdings", 0, 1]);
  p.back(); await sleep(30); assert.deepEqual(p.at(), ["/today", 0, 0]);
});

test("一打開網站就是這一頁（前面沒有別頁）：返回也只關面板，不會離開網站", async () => {
  const p = phone("/holdings"); p.open(); await sleep(10);
  p.back(); await sleep(30);
  assert.deepEqual([p.at(), p.win.left], [["/holdings", 0, 0], undefined]);
});

test("疊兩層：一次關一個；關一個馬上開另一個，紀錄不會多也不會少", async () => {
  const p = phone(); await p.router.push("/holdings");
  p.open(); p.open(); await sleep(10);
  p.back(); await sleep(30); assert.deepEqual(p.at(), ["/holdings", 1, 2]);
  p.back(); await sleep(30); assert.deepEqual(p.at(), ["/holdings", 0, 1]);
  const a = p.open(); await sleep(10); a.x(); p.open(); await sleep(30);
  assert.deepEqual(p.at(), ["/holdings", 1, 2]);
});

test("按 ✕ 關掉：那一格收回來，下一次返回正常離開", async () => {
  const p = phone(); await p.router.push("/holdings");
  const a = p.open(); await sleep(10); a.x(); await sleep(30);
  assert.deepEqual(p.at(), ["/holdings", 0, 1]);
  p.back(); await sleep(30); assert.deepEqual(p.at(), ["/today", 0, 0]);
});

test("從面板點去個股頁再返回：回到原本那頁，再按一次就離開，不會按了沒反應", async () => {
  const p = phone(); await p.router.push("/holdings");
  p.open(); await sleep(10); await p.router.push("/stock/0050"); await sleep(10);
  p.back(); await sleep(40); assert.deepEqual(p.at(), ["/holdings", 0, 1]);
  p.back(); await sleep(30); assert.deepEqual(p.at(), ["/today", 0, 0]);
});

test("打到一半：先問，面板還在；問的時候再按返回＝先不關；兩次都不會離開", async () => {
  const p = phone(); await p.router.push("/money");
  const a = p.open(true); await sleep(10);
  p.back(); await sleep(40); assert.deepEqual([p.at(), p.dialogs()], [["/money", 1, 2], 1]);
  p.back(); await sleep(40); assert.deepEqual([p.at(), p.dialogs()], [["/money", 1, 2], 0]);
  a.dirty = false; p.back(); await sleep(40); assert.deepEqual(p.at(), ["/money", 0, 1]);
});

test("連按兩次很快：面板關掉、也離開；打到一半的還在原頁，之後照樣能用", async () => {
  const p = phone(); await p.router.push("/holdings");
  p.open(); await sleep(10); p.back(); p.back(); await sleep(60);
  assert.deepEqual(p.at(), ["/today", 0, 0]);
  await p.router.push("/money"); await sleep(10);
  const a = p.open(true); await sleep(10); p.back(); p.back(); await sleep(900);
  assert.deepEqual(p.at().slice(0, 2), ["/money", 1]);
  a.x(); await sleep(40); assert.equal(p.at()[0], "/money");
  p.back(); await sleep(40); assert.equal(p.at()[0], "/today");
});

test("重新整理時面板開著：留下的那一格會收掉", async () => {
  const p = phone(); await p.router.push("/holdings");
  p.open(); await sleep(10); p.reload(); await sleep(30);
  assert.deepEqual(p.at(), ["/holdings", 0, 1]);
});

test("回到原位：夠長才捲、最多等一下、他自己先捲就不搶", async () => {
  const page = (h) => { const w = new EventTarget(); w.innerHeight = 800; w.location = { pathname: "/us" }; w.document = { documentElement: { scrollHeight: h } }; return w; };
  const to = { top: 900 };
  assert.equal(await whenTall(to, page(1700)), to);
  const slow = page(500), t = Date.now(); setTimeout(() => { slow.document.documentElement.scrollHeight = 3000; }, 80);
  assert.equal(await whenTall(to, slow), to); assert.ok(Date.now() - t >= 75);
  assert.equal(await whenTall(to, page(500), 120), false);
  const hand = page(500); setTimeout(() => { hand.dispatchEvent(new Event("touchstart")); hand.document.documentElement.scrollHeight = 3000; }, 60);
  assert.equal(await whenTall(to, hand), false);
  const gone = page(500); setTimeout(() => { gone.location.pathname = "/today"; gone.document.documentElement.scrollHeight = 3000; }, 60);
  assert.equal(await whenTall(to, gone), false);
  const back = page(500); setTimeout(() => { back.dispatchEvent(new Event("popstate")); back.document.documentElement.scrollHeight = 3000; }, 60); // 收回面板那一格也會有 popstate，不算
  assert.equal(await whenTall(to, back), to);
});
