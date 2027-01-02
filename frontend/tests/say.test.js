// 用講的記帳：網站上「寫進去」那張卡（say.js、VoiceWaiting.vue）
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
globalThis.localStorage ??= { length: 0, key: () => null, getItem: () => null, setItem() {}, removeItem() {} };
globalThis.window ??= new EventTarget();
const { changeLines, dropIt, getWaiting, pickBank, really, said, sayIt, talk, writeIt } = await import("../src/say.js");

const show = (x) => changeLines(x).map((l) => `${l.label} ${l.from}→${l.to}${l.same ? " 不變" : ""}`);

test("原本多少、會變成多少，一行一個", () => {
  assert.deepEqual(show({ before: { shares: 300, avg_cost: 80 }, after: { shares: 1400, avg_cost: 85.125 } }), ["股數 300→1,400", "均價 80→85.125"]);
  assert.deepEqual(show({ before: { shares: 1, avg_cost: null }, after: { shares: 2, avg_cost: null } }), ["股數 1→2", "均價 沒填→沒填 不變"]);
  assert.deepEqual(show({ before: null, after: { left: 1000, monthly: 0, end: "2030-01" } }), ["剩餘本金 沒有→1,000", "月付金 沒有→0", "到期 沒有→2030-01"]);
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
  assert.equal(v.match(/:disabled="[^"]*!ready[^"]*"/g).length, 3);
  assert.match(v, /api-fresh/);
});

test("在網站上講：送出去、沒有重複，再記一筆、聽不懂、斷線、清空", async () => {
  const seen = [], answers = [];
  let ready = 0;
  window.addEventListener("voice-ready", () => { ready += 1; });
  globalThis.fetch = async (url, o) => {
    seen.push([url.replace("/api/voice/", ""), JSON.parse(o.body)]);
    const [status, body] = answers.shift();
    if (!status) throw new TypeError("斷線");
    return Response.json(body, { status });
  };
  const A = "買了 0050 一百股，八十九塊";
  answers.push([200, { id: 5 }]);
  await sayIt(`  ${A} `);
  assert.deepEqual([ready, talk.sent, talk.error, talk.busy], [1, A, "", false]);
  answers.push([200, { id: null, again: "第 1 項：可能記過了", n: 0 }], [200, { id: null, again: "第 3 項：可能記過了", n: 2 }], [200, { id: 7 }]);
  await sayIt(A);
  assert.deepEqual([talk.again, ready], ["第 1 項：可能記過了", 1]); // 還沒有新的一份
  talk.text = "後來又打了別的"; // 接著的是剛才送出去的那句
  await really();
  await really(); // 一項一項問：前面說過的那項還算數
  assert.deepEqual(seen.map((x) => x[1]), [{ text: A, again: [] }, { text: A, again: [] }, { text: A, again: [0] }, { text: A, again: [0, 2] }]);
  assert.deepEqual([talk.again, ready], ["", 2]);

  answers.push([422, { detail: "0050 還缺成交價，一股多少錢？" }]);
  await sayIt("買了 0050 一百股");
  assert.deepEqual([talk.error, talk.busy, ready], ["0050 還缺成交價，一股多少錢？", false, 2]);
  answers.push([0], [502, {}]); // 回應斷在半路，後端可能已經準備好了：去看一下
  await sayIt(A);
  await sayIt(A);
  assert.deepEqual([ready, talk.busy], [4, false]);

  answers.push([200, { id: 8 }], [200, {}]);
  talk.text = A;
  await sayIt(A);
  said(7); // 別的一份寫好：不清
  assert.equal(talk.text, A);
  talk.text = "後來又打了別的";
  said(8); // 已經在講下一句：不清
  assert.equal(talk.text, "後來又打了別的");
  talk.text = A;
  said(8);
  assert.deepEqual([talk.text, talk.again, talk.error], ["", "", ""]);
  await sayIt("   ");
  await pickBank(8, "甲銀行");
  assert.deepEqual(seen.at(-1), ["bank", { id: 8, bank: "甲銀行", again: [] }]);
});

test("只是試算、聽不懂的，不影響離線時看上次的持股；寫進去才算改過", async () => {
  const { api } = await import("../src/api.js"), kept = new Map();
  Object.assign(globalThis.localStorage, { getItem: (k) => kept.get(k) ?? null, setItem: (k, v) => kept.set(k, v) });
  globalThis.fetch = async () => Response.json([{ id: 1 }]);
  await api.get("/holdings");
  await new Promise((r) => { setTimeout(r, 5); });
  await api.post("/voice/say", { text: "x" });
  globalThis.fetch = async () => { throw new TypeError("斷線"); };
  assert.deepEqual(await api.get("/holdings"), [{ id: 1 }]);
  globalThis.fetch = async () => Response.json({ saved: true });
  await writeIt(1);
  globalThis.fetch = async () => { throw new TypeError("斷線"); };
  await assert.rejects(api.get("/holdings"));
});

test("持股、資產頁上面有輸入框；送出時直接讀框裡的字，不靠輸入事件", () => {
  const read = (p) => readFileSync(new URL(`../src/${p}`, import.meta.url), "utf-8"), v = read("components/SayBox.vue");
  for (const p of ["HoldingsView", "MoneyView"]) assert.match(read(`views/${p}.vue`), /<SayBox \/>/);
  assert.match(v, /keep\(\);\s*await sayIt\(talk\.text\)/);
  assert.match(v, /watch\(\(\) => talk\.text,[^\n]*flush: "sync"/); // 不馬上清的話，寫好後整頁重抓，舊的字會跑回來
  assert.match(v, /font-size: 16px/); // 小於 16px，iPhone 點進去會自動放大
  assert.doesNotMatch(v, /SpeechRecognition/);
});
