// 用講的記帳：網站上「寫進去」那張卡（say.js、VoiceWaiting.vue）
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
globalThis.localStorage ??= { length: 0, key: () => null, getItem: () => null, setItem() {}, removeItem() {} };
globalThis.window ??= new EventTarget();
const { changeLines, dropIt, getWaiting, said, sayIt, talk, writeIt } = await import("../src/say.js");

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

test("在網站上講：送出去、選哪一家、真的又有一筆、聽不懂、清空", async () => {
  const seen = [], answers = [];
  let ready = 0;
  window.addEventListener("voice-ready", () => { ready += 1; });
  globalThis.fetch = async (url, o) => { seen.push([o.method, url, JSON.parse(o.body)]); const [status, body] = answers.shift(); return Response.json(body, { status }); };

  answers.push([200, { id: 5, banks: [{ bank: "甲銀行", ccy: "TWD" }], way: "out" }]);
  await sayIt("  買了 0050 一百股，八十九塊 ");
  assert.deepEqual([talk.id, talk.banks.length, talk.way, ready], [5, 1, "out", 1]);
  talk.text = "後來又打了別的"; // 按銀行時接著的是剛才送出去的那句
  answers.push([200, { id: 6 }]);
  await sayIt("", talk.banks[0]);
  assert.deepEqual([talk.id, talk.banks], [6, []]);
  answers.push([200, { id: null, again: "可能記過了" }]);
  await sayIt("買了 0050 一百股，八十九塊");
  assert.deepEqual([talk.id, talk.again, ready], [null, "可能記過了", 2]);
  answers.push([200, { id: 7 }]);
  await sayIt("", { again: true });
  assert.deepEqual(seen.map((x) => x[2]), [{ text: "買了 0050 一百股，八十九塊" }, { text: "買了 0050 一百股，八十九塊", bank: "甲銀行", ccy: "TWD" },
    { text: "買了 0050 一百股，八十九塊" }, { text: "買了 0050 一百股，八十九塊", again: true }]);
  assert.ok(seen.every((x) => x[0] === "POST" && x[1] === "/api/voice/say"));

  said(7, false); // 按「不要」：字留著改；別的地方來的那一份按了什麼都不動這裡
  assert.equal(talk.text, "後來又打了別的");
  answers.push([422, { detail: "0050 還缺成交價，一股多少錢？" }]);
  await sayIt("買了 0050 一百股");
  assert.deepEqual([talk.error, talk.id, talk.busy, ready], ["0050 還缺成交價，一股多少錢？", null, false, 3]);
  answers.push([200, { id: 8 }]);
  await sayIt("買了 0050 一百股，八十九塊");
  assert.equal(talk.error, "");
  said(99, true);
  assert.equal(talk.text, "後來又打了別的");
  said(8, true); // 寫好了
  assert.deepEqual([talk.text, talk.id, talk.sent], ["", null, null]);
  await sayIt("   ");
  assert.equal(seen.length, 6);
});

test("持倉、資產頁上面有輸入框；送出時直接讀框裡的字，不靠輸入事件", () => {
  const read = (p) => readFileSync(new URL(`../src/${p}`, import.meta.url), "utf-8"), v = read("components/SayBox.vue");
  for (const p of ["HoldingsView", "MoneyView"]) assert.match(read(`views/${p}.vue`), /<SayBox \/>/);
  assert.match(v, /async function send\(\) \{\s*keep\(\);/);
  assert.match(v, /font-size: 16px/); // 小於 16px，iPhone 點進去會自動放大
  assert.doesNotMatch(v, /SpeechRecognition/);
});
