// 分割還沒登記的提醒、今天頁的停損價、均價那格的提示。代號、價格都是編的
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

globalThis.localStorage ||= { getItem: () => null, setItem() {}, removeItem() {} };
const read = (p) => readFileSync(new URL(`../src/${p}`, import.meta.url), "utf-8");
const Y = new Date().getFullYear();
const S = { date: `${Y}-06-18`, kind: "split", before: 200, after: 50, up: 4, down: null, sold: false, shares: 4000 };
const H = { id: 7, stock_id: "1199", name: "編的", market: "tw", shares: 1000, cost: 180, close: 48, close_date: `${Y}-06-20`, stop: null };
const look = () => import("../src/look.js");

test("今天頁：收盤在停損價（含剛好）就列出來，不再說今天沒有要你看的事", async () => {
  const { holdingTodos } = await look();
  const { todayTodo } = await import("../src/site.js");
  const at = (close, stop) => todayTodo({ mine: holdingTodos([{ ...H, close, stop }]) });
  const hit = at(48, 48);
  assert.equal(hit.headline, "今天有 1 件事要你看");
  assert.deepEqual(hit.items, [{ key: "stop7", to: "/holdings?see=7", text: "1199 編的 已到你設的停損價 48（6/20 收盤\u00a048）" }]);
  assert.equal(at(47, 48).count, 1);
  for (const t of [at(48.05, 48), at(48, null), at(null, 48)]) assert.equal(t.headline, "今天沒有要你看的事");
  // 停牌很久的：寫那天的日期，不是今天的
  assert.match(holdingTodos([{ ...H, stop: 50, close_date: "2025-03-04" }])[0].text, /（2025\/3\/4 收盤/);
});

test("停損價那句和持倉頁一樣", async () => {
  const { stopText } = await import("../src/record.js");
  const { holdingTodos } = await look();
  const h = { ...H, stop: 50 };
  assert.equal(holdingTodos([h])[0].text.replace("6/20 ", ""), `1199 編的 ${stopText(h)}`);
});

test("分割還沒登記：說一股變幾股、看起來像大賠；不說碰到停損價", async () => {
  const { holdingTodos, splitText, splitNote, splitAct } = await look();
  const { todos } = await import("../src/record.js");
  const { stopHit } = await import("../src/holdings.js");
  const h = { ...H, split: S };
  assert.equal(splitText(h), "在 6/18 一股變四股，你還沒登記，所以看起來像大賠");
  assert.equal(splitAct(h), "記分割");
  assert.match(splitNote(h), /一股變四股先幫你算好了，和券商的股數對一下再存/);
  const s = { ...h, stop: 160 };
  assert.equal(stopHit(s), false);
  assert.deepEqual(todos(s).map((x) => x.kind), ["split"]);
  assert.match(splitText(s), /你設的停損價 160 如果是之前的價位，也要改/);
  assert.match(splitNote(s), /停損價 160 不會自動改/);
  assert.deepEqual(holdingTodos([s]).map((x) => [x.key, x.to, x.act]), [["split7", "/holdings?split=7", "記分割"]]);
  // 沒填均價、還是賺的：不說大賠
  assert.match(splitText({ ...h, cost: null }), /股數和市值還是舊的$/);
  assert.match(splitText({ ...h, cost: 30 }), /股數和市值還是舊的$/);
});

test("股數算不準的不猜：說算不準、開照券商改", async () => {
  const { splitText, splitAct, splitNote } = await look();
  const say = (x) => { const h = { ...H, split: { ...S, up: null, shares: null, ...x } }; assert.equal(splitAct(h), "照券商改"); return splitText(h); };
  assert.equal(say({ kind: "capital_reduction", before: 10, after: 14.3 }), "在 6/18 減資，可能有退現金，你還沒登記；變成幾股這裡算不準");
  assert.equal(say({ after: 133 }), "在 6/18 分割，比例不是整數，你還沒登記；變成幾股這裡算不準");
  assert.match(say({ kind: "reference", after: 160 }), /股價重新算過（200 → 160），可能是配股或分割.*算不準/);
  assert.match(say({ kind: "reference", after: 400 }), /可能是減資或併股/);
  assert.match(say({ down: 10, after: 2000 }), /^在 6\/18 十股併成一股.*零頭會換成現金，剩幾股這裡算不準$/);
  assert.match(say({ up: 4, sold: true }), /一股變四股.*之後又賣過，剩幾股這裡算不準$/);
  const early = { ...S, sale: `${Y}-06-19` }; // 白天先記了賣出，晚上才看到分割
  assert.match(splitText({ ...H, split: early }), /6\/19 的賣出比分割先記了，要先刪掉那筆$/);
  for (const x of [early, { ...early, sold: true, shares: null }]) assert.match(splitNote({ ...H, split: x }), /先到賣出紀錄刪掉那筆，回來記分割，再記賣出。$/);
  assert.match(splitNote({ ...H, split: { ...S, kind: "capital_reduction", up: null, shares: null, before: 10, after: 14 } }), /減資少掉的不是賣掉，問到時選「原本登記錯」/);
});

test("總額：照樣加總，但說哪一檔的分割還沒登記", async () => {
  const { totals, gapsText } = await import("../src/holdings.js");
  const t = totals([{ ...H, split: S }, { ...H, id: 8, stock_id: "1198" }]).tw;
  assert.equal(t.value, 96000);
  assert.match(gapsText(t), /1199 的分割或減資還沒登記，市值和賺賠不準/);
  assert.doesNotMatch(gapsText(totals([H]).tw), /分割/);
});

test("持倉讀不到時，不能說今天沒有要你看的事", () => {
  assert.match(read("todo.js"), /\n  if \(h\.status !== "fulfilled"\) return null/);
});

test("均價那格說明已含買進手續費；買了那格是成交價，不能這樣說", async () => {
  const { AVG_HINT, avgHint } = await import("../src/record.js");
  assert.equal(AVG_HINT, "照券商的均價填，已含買進手續費");
  assert.deepEqual(["have", "match", "transfer_in", "buy", "sell", "split"].filter((k) => avgHint(k, "1199")), ["have", "match", "transfer_in"]);
  assert.equal(avgHint("have", "QQQ"), "");
  assert.match(read("components/holdings/RecordForm.vue"), /avgHint\(kind, id\)/);
});
