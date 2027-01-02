// 12/25 走查後的修正（持倉和輸入）
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { closeDays, gapsText, missingReason, stopHit, totals } from "../src/holdings.js";
import { cleanNumber, editing, numberProblem, selectOnEnter } from "../src/fields.js";
import { codeLike, resolveStock } from "../src/stocks.js";
import { parseDay } from "../src/dates.js";

const read = (f) => readFileSync(new URL(`../src/${f}`, import.meta.url), "utf-8");
// 假的後端：網址（不看 ?t=）→ 回什麼；回 Error 就是斷線
function fakeApi(fn) {
  const calls = [];
  globalThis.fetch = async (url, { method = "GET", body } = {}) => {
    const p = String(url).replace(/^\/api/, "").replace(/[?&]t=\d+$/, "");
    calls.push(`${method} ${p}`);
    const r = fn(method, p, body && JSON.parse(body));
    if (r instanceof Error) throw r;
    const status = r?.status || 200;
    return { ok: status < 400, status, headers: new Map(), json: async () => (r?.status ? { detail: r.detail } : r), clone() { return this; } };
  };
  return calls;
}
globalThis.localStorage ||= { getItem: () => null, setItem() {} };
const { failText, recordSale, sendOnce } = await import("../src/sell.js"); // 會讀 localStorage，要等上面那行

test("數字欄：逗號、全形、空白、NT$、元、股先拿掉；5張、3萬留著讓欄位說格式錯誤", () => {
  for (const [a, b] of [["12,340", "12340"], ["１２３４０", "12340"], ["1，234.5", "1234.5"], ["NT$45.67", "45.67"], ["1 234 股", "1234"], ["50,000元", "50000"], ["US$ 1.5", "1.5"], ["36.", "36."]]) assert.equal(cleanNumber(a), b, a);
  assert.equal(cleanNumber("5張"), "5張");
  assert.equal(numberProblem("5張", { int: true }), "格式錯誤");
  assert.equal(numberProblem("1e5"), "格式錯誤");
  assert.equal(numberProblem("-5", { int: true, min: 1 }), "不能小於 1");
  assert.equal(numberProblem("0", { int: true, min: 1 }), "不能小於 1");
  assert.equal(numberProblem("1.5", { int: true, min: 1 }), "只能是整數");
  assert.equal(numberProblem("2000", { int: true, min: 1, max: 1000 }), "不能超過 1,000");
  assert.equal(numberProblem("-1"), "不能是負數");
  for (const ok of ["", "36.", ".5", "12340"]) assert.equal(numberProblem(ok), "", ok);
});

test("onInputCapture：在元件看到之前就清好；中文輸入法選字中不動，選完才清；日期欄不清", () => {
  const el = (value) => ({ tagName: "INPUT", value, selectionStart: value.length, setSelectionRange(a) { this.at = a; } });
  const f = selectOnEnter();
  const a = el("12,340");
  f.onInputCapture({ target: a });
  assert.deepEqual([a.value, a.at], ["12340", 5]);
  const b = el("100股");
  f.onInputCapture({ target: b, isComposing: true });
  assert.equal(b.value, "100股");
  f.onCompositionendCapture({ target: b, isComposing: true });
  assert.equal(b.value, "100");
  assert.equal(selectOnEnter(false).onInputCapture, undefined);
  assert.equal(parseDay("２０２５１２０１", "2026-12-24"), "2025-12-01");
  assert.equal(editing.n, 0);
});

test("resolveStock：代號不分大小寫和全形、名稱要完全一樣，找不到回 null；沒收錄的代號用 codeLike 認", async () => {
  const all = [{ stock_id: "0056", name: "元大高股息" }, { stock_id: "00631L", name: "元大台灣50正2" }, { stock_id: "2330", name: "台積電" }, { stock_id: "QQQ", name: "Invesco QQQ" }];
  fakeApi((m, p) => { const q = decodeURIComponent(p.split("q=")[1]); return all.filter((s) => s.stock_id.startsWith(q) || s.name.toUpperCase().includes(q)); });
  for (const [t, id] of [["台積電", "2330"], ["２３３０", "2330"], [" 00631l ", "00631L"], ["元大高股息", "0056"], ["qqq", "QQQ"]]) assert.equal((await resolveStock(t))?.stock_id, id, t);
  all.unshift({ stock_id: "2315", name: "神達" }, { stock_id: "3706", name: "神達", close: 60.8 }); // 同名的舊代號已下市
  assert.equal((await resolveStock("神達")).stock_id, "3706");
  for (const t of ["元大高", "0O56", "", "NVDA", "233"]) assert.equal(await resolveStock(t), null, t);
  assert.deepEqual(["00999a", "nvda", "BRK.B", "９９９９"].map(codeLike), ["00999A", "NVDA", "BRK-B", "9999"]);
  for (const t of ["0O56", "台積電", "元大高", "233", "12345678", "ABCDEF"]) assert.equal(codeLike(t), "", t);
});

test("存了但回應丟掉：重讀看得出來就算存好；真的沒存到照說；重讀也失敗就說不確定，不說儲存失敗", async () => {
  let shares = 1000;
  const trades = [];
  const sell = { holdingId: 1, stockId: "0056", shares: 300, price: 36, soldOn: "2026-12-16", known: new Set([1]) };
  let lost = true, down = false;
  const calls = fakeApi((m, p, b) => {
    if (down) return new TypeError("Failed to fetch");
    if (m === "POST") {
      if (lost) { shares -= b.shares; trades.unshift({ id: 9, stock_id: "0056", shares: b.shares, price: b.price, sold_on: b.sold_on, pnl: -50, market: "tw" }); }
      return { status: 502, detail: null };
    }
    return p === "/holdings" ? [{ id: 1, stock_id: "0056", shares }] : trades;
  });
  const r = await recordSale(sell);
  assert.deepEqual(r, { pnl: -50, market: "tw", left: 700 });
  assert.equal(calls.filter((x) => x.startsWith("POST")).length, 1);
  // 網站有回話（4xx）：照它說的講，不說連不上
  await assert.rejects(sendOnce(async () => { throw Object.assign(new Error("最多只有 500 股"), { status: 422 }); }, () => assert.fail("不用重讀")), /最多只有 500 股/);
  lost = false; // 這次真的沒存到
  const e1 = await recordSale({ ...sell, known: new Set([1, 9]) }).catch((e) => e);
  assert.equal(failText(e1), "儲存失敗：網站沒有回應，請稍後再試");
  down = true;
  const e2 = await recordSale({ ...sell, known: new Set([1, 9]) }).catch((e) => e);
  assert.match(failText(e2), /無法確認有沒有儲存/);
  assert.doesNotMatch(failText(e2), /儲存失敗/);
  assert.equal(await sendOnce(async () => "好", () => assert.fail("成功就不用重讀")), "好");
});

test("持股總額：未填均價的要說；全部缺價不寫 NT$ 0；現價日期分台股美股；到停損價只說到了", () => {
  const rows = [{ stock_id: "2317", shares: 1000, cost: null, close: 212, close_date: "2026-12-16" }, { stock_id: "0056", shares: 10, cost: 36, close: null, name: "元大高股息" },
    { stock_id: "2330", shares: 10, cost: 1000, close: 2000, close_date: "2026-12-16" }, { stock_id: "QQQ", market: "us", shares: 1, cost: 1, close: 2, close_date: "2026-12-23" }];
  assert.equal(gapsText(totals(rows).tw), "（0056 無股價，未計入；2317 未填均價，未計入損益）");
  assert.equal(gapsText(totals(rows).us), "");
  const y = new Date().getFullYear() === 2026 ? "" : "2026/";
  assert.equal(closeDays(rows), `台股 ${y}12/16、美股 ${y}12/23`);
  assert.equal(closeDays(rows.slice(0, 3)), `${y}12/16`);
  assert.equal(closeDays([]), "");
  assert.equal(missingReason(rows[1]), "尚無收盤價");
  assert.equal(stopHit({ close: 35.4, stop: 36 }), true);
  assert.equal(stopHit({ close: 36, stop: 36 }), true);
  for (const h of [{ close: 36.1, stop: 36 }, { close: null, stop: 36 }, { close: 1, stop: null }]) assert.equal(stopHit(h), false);
});

test("持股頁的接線：存停損價用最新的股數、讀不到有再試一次、草稿放在元件外面、不用瀏覽器原生提示", () => {
  const view = read("views/HoldingsView.vue"), writes = read("sell.js"), panel = read("components/holdings/StockPanel.vue"), flow = read("flow.js");
  const stop = writes.slice(writes.indexOf("export async function putStop"), writes.indexOf("export const delHolding"));
  assert.match(stop, /await rowOf\(id\)/); // 股數、均價照剛重讀的那一列
  assert.match(writes, /const rowOf = async \(id\) => \(await readNow\("\/holdings"\)\)/);
  assert.match(flow, /^export const drafts = reactive/m);
  assert.match(flow, /^export const flow = reactive/m);
  for (const v of [panel, view]) assert.match(v, /再試一次/);
  assert.match(view, /trackEditing\(/);
  assert.doesNotMatch(view, /<StockPicker[^>]*required/);
  assert.match(read("record.js"), /已達停損價/);
  assert.match(view, /todos\(/);
});
