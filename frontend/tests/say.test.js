// 用講的記帳：網站上「寫進去」那張卡（say.js、VoiceWaiting.vue）
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
globalThis.localStorage ??= { length: 0, key: () => null, getItem: () => null, setItem() {}, removeItem() {} };
globalThis.window ??= new EventTarget();
const { changeLines, dropIt, getWaiting, writeIt } = await import("../src/say.js");

const show = (x) => changeLines(x).map((l) => `${l.label} ${l.from}→${l.to}${l.same ? " 不變" : ""}`);

test("原本多少、會變成多少，一行一個", () => {
  assert.deepEqual(show({ before: { shares: 300, avg_cost: 80 }, after: { shares: 1400, avg_cost: 85.125 } }), ["股數 300→1,400", "均價 80→85.125"]);
  assert.deepEqual(show({ before: { shares: 1, avg_cost: null }, after: { shares: 2, avg_cost: null } }), ["股數 1→2", "均價 沒填→沒填 不變"]);
  assert.deepEqual(show({ before: null, after: { left: 1000, monthly: 0, end: "2030-01" } }), ["還剩本金 沒有→1,000", "每月還 沒有→0", "還到 沒有→2030-01"]);
  assert.deepEqual(show({ before: { stop: null }, after: { stop: 70 } }), ["停損價 沒設→70"]);
  assert.deepEqual(show({ before: { watch: "沒有" }, after: { watch: "有" } }), ["在這一組 沒有→有"]);
  assert.deepEqual(show({ before: { amount: 5 }, after: null }), ["金額 5→拿掉"]);
  assert.deepEqual(show({ before: { shares: 2, avg_cost: 1 }, after: { shares: 0, avg_cost: null }, realized: { pnl: 1234.5, fees: 1 } }).at(-1), "這筆賺賠 →+1,234.5");
  assert.deepEqual(show({ before: { shares: 2, avg_cost: 1 }, after: { shares: 0, avg_cost: null } }), ["股數 2→0"]);
});

test("金額不留在手機；按的時候只送編號", async () => {
  const seen = [];
  globalThis.fetch = async (url, o) => { seen.push([o.method, String(url).replace(/t=\d+/, "t="), o.body]); return Response.json({ waiting: null }); };
  assert.equal(await getWaiting(), null);
  await writeIt(7);
  await dropIt(8);
  assert.deepEqual(seen, [["GET", "/api/voice/waiting?t=", undefined], ["POST", "/api/voice/confirm", '{"id":7}'], ["POST", "/api/voice/drop", '{"id":8}']]);
});

test("每一頁都看得到；剛跳出來先不能按；寫好之後畫面重抓", () => {
  const read = (p) => readFileSync(new URL(`../src/${p}`, import.meta.url), "utf-8"), v = read("components/VoiceWaiting.vue");
  assert.match(read("App.vue"), /<VoiceWaiting \/>\s*<RouterView/);
  assert.equal(v.match(/:disabled="[^"]*!ready"/g).length, 2);
  assert.match(v, /api-fresh/);
});
