// 今天、持倉、資產頁（2027/1/2 請人看過之後改的）。數字都是編的
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { nearDay } from "../src/dates.js";
import { closeDays, closeParts, dayTotal, gapsText, totals } from "../src/holdings.js";
import { lines, wealth } from "../src/wealth.js";
import { dayRow, lateText } from "../src/wealthlog.js";
import { usSession } from "../src/when.js";

const read = (p) => readFileSync(new URL(`../src/${p}`, import.meta.url), "utf-8");
const row = (id, x = {}) => ({ id, stock_id: id, shares: 100, cost: 10, close: 11, close_date: "2026-12-31", day: "2026-12-31", day_pnl: 50, day_base: 1000, ...x });

test("那一天賺賠：不知道的不當 0、寫出來；沒有這幾欄或一檔都不知道就不顯示", () => {
  const all = [row("1101"), row("1102", { day_pnl: -20, day_base: 1000 })];
  assert.deepEqual(dayTotal(all), { day: "2026-12-31", pnl: 30, ret: 0.015, unknown: [] });
  const part = [...all, row("1103", { day_pnl: null, day_base: null })], d = dayTotal(part);
  assert.deepEqual([d.pnl, d.ret, d.unknown], [30, 0.015, ["1103"]]);
  assert.match(gapsText(totals(part).tw, d), /1103 無 (2026\/)?12\/31 當日損益，未計入/);
  assert.equal(gapsText(totals(all).tw, dayTotal(all)), "");
  // 停在更早那天的不混進來（gapsText 本來就會說只有哪天的收盤價）；缺價、分割沒登記的也不重複說
  const mixed = [row("1101"), row("1104", { day: "2026-12-29", close_date: "2026-12-29", day_pnl: 999 }), row("1105", { close: null, close_date: null, day: null, day_pnl: null }), row("1106", { split: { up: 4 }, day_pnl: -9999 })];
  assert.deepEqual([dayTotal(mixed).pnl, dayTotal(mixed).unknown], [50, []]);
  const { day, day_pnl, day_base, ...old } = row("1101");
  assert.equal(dayTotal([old]), null);
  assert.equal(dayTotal([row("1101", { day_pnl: null, day_base: null })]), null);
  assert.equal(dayTotal([]), null);
  assert.equal(dayTotal([row("1101", { day_pnl: 0 })]).pnl, 0); // 真的沒漲跌就是 0
  assert.equal(dayTotal([row("1101", { day_base: null })]).ret, null);
});

test("日期：半年內不寫年份，更早的才寫", () => {
  const now = Date.parse("2027-01-02T10:00:00+08:00");
  assert.deepEqual(["2026-12-31", "2027-01-01", "2026-05-01", null].map((d) => nearDay(d, now)).slice(0, 2), ["12/31", "1/1"]);
  assert.match(nearDay("2024-05-01", now), /^2024\/5\/1$/);
  assert.equal(nearDay(null, now), "—");
});

test("下次開盤不能是過去的時間；下單那邊照舊從資料日往後數", () => {
  const at = (s) => usSession("2026-12-31", ["2027-01-01"], Date.parse(s));
  assert.equal(at("2027-01-04T22:29:00+08:00"), "1/4（一）22:30");
  assert.equal(at("2027-01-04T23:00:00+08:00"), "1/5（二）22:30");
  assert.equal(at("2027-01-05T07:00:00+08:00"), "1/5（二）22:30");
  assert.equal(at("2027-01-07T09:30:00+08:00"), "1/7（四）22:30"); // 更新停了好幾天
  assert.equal(usSession("2026-12-31", ["2027-01-01"]), "1/4（一）22:30");
});

test("收盤比應該有的那天舊：標出來，台股美股分開看；那天的淨資產先不記", () => {
  const H = [row("0050"), row("VOO", { market: "us" })], go = (tw, us) => closeParts(H, { expected: tw, us: { expected: us } }).map((x) => [x.text.replace("2026/", ""), x.old]);
  assert.deepEqual(go("2026-12-31", "2026-12-31"), [["12/31", false]]);
  assert.deepEqual(go("2027-01-06", "2026-12-31"), [["台股 12/31", true], ["美股 12/31", false]]);
  assert.deepEqual(go("2027-01-06", "2027-01-05"), [["12/31", true]]);
  assert.deepEqual(closeParts(H).map((x) => x.old), [false]); // 不知道應該有哪天就不標
  assert.match(closeDays(H), /12\/31$/);
  const D = { cash: [{ bank: "甲", ccy: "TWD", amount: 1, on: "2026-12-31" }], loans: [], fx: { rate: 30 } }, w = wealth(H, D);
  assert.equal(lateText(H, { expected: "2026-12-31" }), "");
  assert.ok(dayRow(w, D, "2027-01-02", "").row);
  assert.match(dayRow(w, D, "2027-01-07", lateText(H, { expected: "2027-01-06" })).why, /^台股收盤價只更新到 (2026\/)?12\/31，今天的淨資產先不記錄$/);
  // 兩個市場停在同一天、或只有一個市場：不能說成那天還沒更新
  const same = H.map((x) => ({ ...x, close_date: "2026-12-30" }));
  for (const h of [same, [same[0]]]) assert.match(lateText(h, { expected: "2026-12-31", us: { expected: "2026-12-31" } }), /^收盤價只更新到 (2026\/)?12\/30$/);
});

test("風險檢查：那一列寫出 0050 現在多少元，今天頁的提醒句不變", () => {
  const d = { cash: [{ ccy: "TWD", amount: 1000, on: "2026-12-31" }], loans: [{ bank: "甲", left: 9000, monthly: 10, on: "2026-12-31" }], lines: {} };
  const w = wealth([{ stock_id: "0050", shares: 100, close: 100 }], d), l = lines(w, {}, { price: 100, peak: 112, limit: 49 }).find((x) => x.key === "bust");
  assert.equal(l.name, "0050 跌到多少還不清信貸（收盤價 100 元）");
  assert.match(l.text, /^0050 跌到 \d+ 元時，股票全部賣掉加上現金也還不清信貸，標準是 49 元以下$/);
  assert.match(read("views/MoneyView.vue"), /<th>目前<\/th><th>標準<\/th>/);
});

test("手機放不下時先丟市場那兩份，持股要留著；「先顯示上次的數字」只在這一頁真的有的時候說", async () => {
  const store = new Map(); let room = 400;
  const used = (k) => [...store].reduce((n, [a, v]) => n + (a === k ? 0 : v.length), 0);
  const was = [globalThis.localStorage, globalThis.fetch, globalThis.window];
  globalThis.localStorage = { getItem: (k) => store.get(k) ?? null, removeItem: (k) => store.delete(k), setItem(k, v) { if (used(k) + v.length > room) throw new Error("QuotaExceeded"); store.set(k, v); } };
  globalThis.window = new EventTarget();
  let up = true;
  globalThis.fetch = async (u) => (up ? new Response(JSON.stringify({ u, x: "y".repeat(u.includes("dashboard") ? 200 : 100) }), { headers: { "content-type": "application/json" } }) : new Response("", { status: 502 }));
  try {
    const { api, live, shownAt } = await import("../src/api.js");
    await api.get("/dashboard"); assert.ok(store.has("api:/dashboard"));
    await api.get("/holdings"); await api.get("/today");
    assert.deepEqual([...store.keys()], ["api:/holdings", "api:/today"]); // 第三份放不下：丟市場的
    await api.get("/us/dashboard");
    assert.deepEqual([...store.keys()], ["api:/holdings", "api:/today"]); // 大的自己放不下：別的不動
    room = 9999; await api.get("/dashboard");
    up = false; await api.get("/today"); // 紅點在背景讀的
    assert.ok(live.failed && shownAt("/today"));
    assert.deepEqual(["/", "/money", "/stock/0050", "/us"].map(shownAt), [null, null, null, null]);
    await api.get("/dashboard"); assert.ok(shownAt("/") > 1e12);
  } finally { [globalThis.localStorage, globalThis.fetch, globalThis.window] = was; }
});

test("畫面釘住的幾件：美股不寫扣費後、程式出錯有再試一次、SayBox 不叫試算", () => {
  for (const f of ["views/HoldingsView.vue", "components/holdings/StockPanel.vue"]) { assert.match(read(f), /未實現損益<\//, f); assert.doesNotMatch(read(f).match(/<[^<>]*>未實現損益<[\s\S]*?\n/)[0], /扣/, f); }
  assert.match(read("views/HoldingsView.vue"), /market\.us \? "損益以美元計算，不含匯差，未扣除賣出手續費。" : `損益已扣除賣出手續費/);
  const app = read("App.vue");
  assert.match(app, /onErrorCaptured\(/);
  assert.match(app, /頁面發生錯誤　<NButton size="small" @click="again">再試一次/);
  assert.match(app, /live\.waking && savedText/);
  assert.doesNotMatch(read("components/SayBox.vue"), /試算/);
  assert.match(read("components/UsToday.vue"), /us_holidays, Date\.now\(\)\)/);
});
