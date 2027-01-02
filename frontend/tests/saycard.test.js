// 「要寫進去嗎？」那張卡一步一步走過（src/saycard.js）：斷線、按到一半又講一句、選銀行。後端是假的，照 voice.py 的規則回。
import { beforeEach, test } from "node:test";
import assert from "node:assert/strict";
globalThis.localStorage ??= { length: 0, key: () => null, getItem: () => null, setItem() {}, removeItem() {} };
globalThis.window ??= new EventTarget();
const { sayCard } = await import("../src/saycard.js");
const { sayIt, talk } = await import("../src/say.js");

let rows, hook, S, news, wrote;
const wait = (ms) => new Promise((r) => { setTimeout(r, ms); });
const cut = () => { throw new TypeError("斷線"); };
const add = (x) => {
  for (const r of rows) if (r.s === "pending") r.s = "old";
  rows.push({ id: rows.length + 1, s: "pending", ...x });
  return { id: rows.length };
};
const API = {
  waiting: () => {
    const r = rows.find((x) => x.s === "pending");
    return { waiting: r ? { id: r.id, seconds: 900, undo: Boolean(r.undo), changes: [{ what: r.what }], ...(r.banks ? { banks: ["甲", "乙", "重"], way: "out" } : {}) } : null };
  },
  confirm: ({ id }) => {
    const r = rows[id - 1];
    if (r.s === "no" || r.s === "old") return [409, "這一份已經作廢了，沒有寫"];
    const already = r.s === "done";
    r.s = "done"; r.times = (r.times ?? 0) + !already;
    return { saved: true, already };
  },
  drop: ({ id }) => {
    const r = rows[id - 1], ok = r.s === "pending";
    if (ok) r.s = "no";
    return { dropped: ok, saved: r.s === "done" };
  },
  say: ({ text, again }) => (text.includes("缺") ? [422, "還缺成交價"] : text.includes("又一筆") && !again.length ? { id: null, again: "可能記過了", n: 0 }
    : add({ what: text, banks: text.includes("買"), undo: text.startsWith("復原") })),
  bank: ({ id, bank, again }) => {
    const r = rows[id - 1];
    if (r.s !== "pending") return [409, r.s === "done" ? `這一份剛才已經寫進去了，是第 ${id} 筆，沒有再動` : "這一份已經作廢了"];
    if (bank === "甲") return [422, "扣完會變成負的"];
    return bank === "重" && !again.length ? { id: null, again: "重 剛剛已經減少過一樣的金額", n: 1 } : add({ what: `${r.what}＋${bank}` });
  },
};
globalThis.fetch = async (url, o) => {
  const p = String(url).replace("/api/voice/", "").replace(/\?.*/, ""), h = hook[p] ?? {};
  if (h.before) await h.before();
  const out = API[p](o.body && JSON.parse(o.body));
  if (h.after) await h.after(); // 後端做了，回應沒到
  return Array.isArray(out) ? Response.json({ detail: out[1] }, { status: out[0] }) : Response.json(out);
};
beforeEach(() => {
  rows = []; hook = {}; news = 0; wrote = 0;
  Object.assign(talk, { text: "", busy: false, error: "", again: "", ok: [], sent: "", id: null, of: "", lost: false });
  S = sayCard({ onNew: () => { news += 1; }, onWrote: () => { wrote += 1; }, armMs: 0 });
});
const speak = async (text) => { talk.text = text; await sayIt(text); await S.fetchNew(); };
const what = () => S.job.value?.changes[0].what;

test("講、寫進去、復原", async () => {
  await speak("賣 A");
  assert.deepEqual([what(), S.ready.value, news], ["賣 A", false, 1]);
  await wait(5);
  assert.equal(S.ready.value, true);
  await S.press(true);
  assert.deepEqual([S.job.value, S.done.value, S.undoId.value, talk.text, wrote], [null, "已儲存（第 1 筆）。", 1, "", 1]);
  await S.undo();
  await S.fetchNew();
  assert.equal(S.job.value.undo, true);
  await S.press(true);
  assert.deepEqual([S.done.value, S.undoId.value], ["已復原。", null]);
});

test("按「不要」：沒有寫，字留著改", async () => {
  await speak("賣 A");
  await S.press(false);
  assert.deepEqual([S.done.value, talk.text, rows[0].s, wrote], ["已取消，資料未修改。", "賣 A", "no", 0]);
});

test("寫進去了但回應斷掉，再按「不要」：不能說沒有動", async () => {
  await speak("賣 A");
  hook = { confirm: { after: cut } };
  await S.press(true);
  assert.match(S.error.value, /無法確認有沒有儲存/);
  hook = {};
  await S.press(false);
  assert.deepEqual([S.done.value, S.undoId.value, rows[0].times, wrote], ["先前已儲存（第 1 筆）。", 1, 1, 1]);
});

test("寫進去了但回應斷掉：下一輪自己問清楚，只寫一次；根本沒送到的也一樣", async () => {
  for (const when of ["after", "before"]) {
    await speak("賣 A");
    hook = { confirm: { [when]: cut } };
    await S.press(true);
    hook = {};
    await S.look();
    if (when === "before") { assert.equal(what(), "賣 A"); await S.press(true); }
    assert.deepEqual([S.done.value, rows.at(-1).times], [`已儲存（第 ${rows.length} 筆）。`, 1]);
  }
});

test("寫進去了但回應斷掉，接著講下一句：新的那張要說前一份寫了沒", async () => {
  await speak("賣 A");
  hook = { confirm: { after: cut } };
  await S.press(true);
  hook = {};
  await speak("賣 C");
  assert.deepEqual([what(), S.note.value, rows[0].times, rows[1].s, talk.text], ["賣 C", "前一筆：已儲存（第 1 筆）。", 1, "pending", "賣 C"]);
  hook = { confirm: { before: cut } };
  await S.press(true);
  hook = {};
  await speak("賣 D");
  assert.deepEqual([what(), S.note.value, rows[1].s], ["賣 D", "", "old"]); // 沒寫的，卡片上的提醒由後端說
});

test("之前問的回答晚到：寫好的不會又跳回來", async () => {
  await speak("賣 A");
  hook = { waiting: { after: () => wait(40) } };
  const late = S.look();
  await wait(5);
  await S.press(true);
  await late;
  assert.deepEqual([S.job.value, S.done.value], [null, "已儲存（第 1 筆）。"]);
});

test("上一份還沒按，下一句沒聽懂或在問是不是又有一筆：寫上一份不清掉下一句", async () => {
  await speak("賣 A");
  talk.text = "賣 B 缺"; await sayIt(talk.text);
  await S.press(true);
  assert.deepEqual([talk.text, talk.error], ["賣 B 缺", "還缺成交價"]);
  await speak("賣 A");
  talk.text = "又一筆 B"; await sayIt(talk.text);
  await S.press(true);
  assert.deepEqual([talk.text, talk.again], ["又一筆 B", "可能記過了"]);
});

test("寫到一半又講一句：兩件都說清楚", async () => {
  await speak("賣 A");
  hook = { confirm: { after: () => wait(40) } };
  const p = S.press(true);
  await wait(5);
  const q = speak("賣 D");
  await p; await q;
  assert.deepEqual([what(), S.note.value, talk.text, rows[0].times], ["賣 D", "前一筆：已儲存（第 1 筆）。", "賣 D", 1]);
});

test("選銀行：餘額不夠可以再選；換好之後是新的一張，寫好會清空框", async () => {
  await speak("買 A");
  await S.pick("甲");
  assert.deepEqual([S.error.value, what(), S.job.value.banks.length], ["扣完會變成負的。沒有選到甲", "買 A", 3]);
  await S.pick("乙");
  assert.deepEqual([S.error.value, what(), S.job.value.banks], ["", "買 A＋乙", undefined]);
  await S.press(true);
  assert.deepEqual([S.done.value, talk.text], ["已儲存（第 2 筆）。", ""]);
});

test("選的銀行剛剛有一筆一樣的：問過才記", async () => {
  await speak("買 A");
  await S.pick("重");
  assert.deepEqual([S.twice.value.text, what()], ["重 剛剛已經減少過一樣的金額", "買 A"]);
  await S.pickAgain();
  assert.deepEqual([S.twice.value, what()], [null, "買 A＋重"]);
});

test("選好銀行但回應斷掉：自己找到換好的那一張", async () => {
  await speak("買 A");
  hook = { bank: { after: cut } };
  await S.pick("乙");
  assert.deepEqual([what(), S.error.value], ["買 A＋乙", ""]);
  await S.press(true);
  assert.equal(talk.text, "");
});

test("已經在別的地方寫掉的，選銀行不能說沒有寫", async () => {
  await speak("買 A");
  API.confirm({ id: 1 });
  await S.pick("乙");
  assert.deepEqual([S.job.value, S.done.value], [null, "這一份剛才已經寫進去了，是第 1 筆，沒有再動"]);
});

test("講的回應斷掉但準備好了：拿得到，錯誤收掉", async () => {
  hook = { say: { after: cut } };
  await speak("賣 A");
  assert.deepEqual([what(), talk.error], ["賣 A", ""]);
  await S.press(true);
  assert.equal(talk.text, "");
});

test("按的時候剛好輪到自動看一次：結果不會跑到之後不相干的那一張", async () => {
  await speak("賣 A");
  hook = { confirm: { after: () => wait(40) } };
  const p = S.press(true);
  await wait(5);
  await S.look();
  await p;
  hook = {};
  assert.equal(S.done.value, "已儲存（第 1 筆）。");
  await speak("賣 Z");
  assert.deepEqual([what(), S.note.value], ["賣 Z", ""]);
});

test("在別台按掉的：這台要說寫好了，不能說過了時間沒有寫；問不到就說不確定", async () => {
  await speak("賣 A");
  API.confirm({ id: 1 });
  await S.look();
  assert.deepEqual([S.job.value, S.done.value, S.undoId.value, wrote], [null, "已儲存（第 1 筆）。", 1, 1]);
  await speak("賣 B");
  API.confirm({ id: 2 });
  hook = { drop: { before: cut } };
  await S.look();
  assert.match(S.done.value, /請到持股頁、資產頁確認有沒有儲存/);
});

test("已經在別台寫掉、又有新的一份在等：兩件都看得到", async () => {
  await speak("買 A");
  API.confirm({ id: 1 });
  add({ what: "賣 B" });
  await S.pick("乙");
  assert.deepEqual([what(), S.note.value], ["賣 B", "前一筆：這一份剛才已經寫進去了，是第 1 筆，沒有再動"]);
});
