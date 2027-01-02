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

test("今天頁：收盤在停損價（含剛好）就列出來，不再說今天沒有提醒", async () => {
  const { holdingTodos } = await look();
  const { todayTodo } = await import("../src/site.js");
  const at = (close, stop) => todayTodo({ mine: holdingTodos([{ ...H, close, stop }]) });
  const hit = at(48, 48);
  assert.equal(hit.headline, "今天有 1 則提醒");
  assert.deepEqual(hit.items, [{ key: "stop7", to: "/holdings?see=7", text: "1199 編的 已達停損價 48（6/20 收盤價\u00a048）" }]);
  assert.equal(at(47, 48).count, 1);
  for (const t of [at(48.05, 48), at(48, null), at(null, 48)]) assert.equal(t.headline, "今天沒有提醒");
  // 停牌很久的：寫那天的日期，不是今天的
  assert.match(holdingTodos([{ ...H, stop: 50, close_date: "2025-03-04" }])[0].text, /（2025\/3\/4 收盤/);
});

test("停損價那句和持股頁一樣", async () => {
  const { stopText } = await import("../src/record.js");
  const { holdingTodos } = await look();
  const h = { ...H, stop: 50 };
  assert.equal(holdingTodos([h])[0].text.replace("6/20 ", ""), `1199 編的 ${stopText(h)}`);
});

test("分割還沒登記：說 1 股分割為幾股、目前損益會顯示大幅虧損；不說碰到停損價", async () => {
  const { holdingTodos, splitText, splitNote, splitAct } = await look();
  const { todos } = await import("../src/record.js");
  const { stopHit } = await import("../src/holdings.js");
  const h = { ...H, split: S };
  assert.equal(splitText(h), "6/18 1 股分割為 4 股，尚未新增，目前損益會顯示大幅虧損");
  assert.equal(splitAct(h), "新增股票分割");
  assert.match(splitNote(h), /已依 1 股分割為 4 股試算，請和券商的股數核對後再儲存/);
  const s = { ...h, stop: 160 };
  assert.equal(stopHit(s), false);
  assert.deepEqual(todos(s).map((x) => x.kind), ["split"]);
  assert.match(splitText(s), /停損價 160 如果是調整前的價位，請一起修改/);
  assert.match(splitNote(s), /停損價 160 不會自動調整/);
  assert.deepEqual(holdingTodos([s]).map((x) => [x.key, x.to, x.act]), [["split7", "/holdings?split=7", "新增股票分割"]]);
  // 沒填均價、還是賺的：不說大賠
  assert.match(splitText({ ...h, cost: null }), /股數與市值尚未調整$/);
  assert.match(splitText({ ...h, cost: 30 }), /股數與市值尚未調整$/);
});

test("股數算不準的不猜：說算不準、開照券商改", async () => {
  const { splitText, splitAct, splitNote } = await look();
  const say = (x) => { const h = { ...H, split: { ...S, up: null, shares: null, ...x } }; assert.equal(splitAct(h), "調整股數"); return splitText(h); };
  assert.equal(say({ kind: "capital_reduction", before: 10, after: 14.3 }), "6/18 減資，可能退還現金，尚未新增，算不出股數");
  assert.equal(say({ after: 133 }), "6/18 股票分割，比例不是整數，尚未新增，算不出股數");
  assert.match(say({ kind: "reference", after: 160 }), /參考價調整（200 → 160），可能為股票股利或分割.*算不出股數/);
  assert.match(say({ kind: "reference", after: 400 }), /可能為減資或反分割/);
  assert.match(say({ down: 10, after: 2000 }), /^6\/18 10 股合併為 1 股.*不足 1 股的會換成現金，算不出剩下幾股$/);
  assert.match(say({ up: 4, sold: true }), /1 股分割為 4 股.*之後還有賣出，算不出剩下幾股$/);
  const early = { ...S, sale: `${Y}-06-19` }; // 白天先記了賣出，晚上才看到分割
  assert.match(splitText({ ...H, split: early }), /6\/19 的賣出是在新增股票分割之前記的，請先刪除那筆賣出$/);
  for (const x of [early, { ...early, sold: true, shares: null }]) assert.match(splitNote({ ...H, split: x }), /請先到「交易紀錄」的「賣出」刪除那筆，新增股票分割後，再重新新增賣出。$/);
  assert.match(splitNote({ ...H, split: { ...S, kind: "capital_reduction", up: null, shares: null, before: 10, after: 14 } }), /減資減少的股數不是賣出，問你是否已賣出時，請選「原本股數有誤」/);
  assert.ok(read("components/holdings/RecordForm.vue").includes(">原本股數有誤</button>")); // 提示叫人選的按鈕，名字要一樣
});

test("總額：照樣加總，但說哪一檔的分割還沒登記", async () => {
  const { totals, gapsText } = await import("../src/holdings.js");
  const t = totals([{ ...H, split: S }, { ...H, id: 8, stock_id: "1198" }]).tw;
  assert.equal(t.value, 96000);
  assert.match(gapsText(t), /1199 的股票分割或減資尚未新增，市值和損益不正確/);
  assert.doesNotMatch(gapsText(totals([H]).tw), /分割/);
});

test("持股讀不到時，不能說今天沒有提醒", () => {
  assert.match(read("todo.js"), /\n  if \(h\.status !== "fulfilled"\) return null/);
});

test("均價那格說明已含買進手續費；買了那格是成交價，不能這樣說", async () => {
  const { AVG_HINT, avgHint } = await import("../src/record.js");
  assert.equal(AVG_HINT, "請填券商顯示的均價（已含買進手續費）");
  assert.deepEqual(["have", "match", "transfer_in", "buy", "sell", "split"].filter((k) => avgHint(k, "1199")), ["have", "match", "transfer_in"]);
  assert.equal(avgHint("have", "QQQ"), "");
  assert.match(read("components/holdings/RecordForm.vue"), /avgHint\(kind, id\)/);
});
