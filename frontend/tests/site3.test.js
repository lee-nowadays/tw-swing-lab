// 第七輪第三批（審查 r7/A-site2 嚴重-1、中-1～中-3、輕-6）：用原始碼核對把接線釘住
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";
import { LATER_KEYS, LATER_TEXT, laterNote, registerState } from "../src/site.js";

const SRC = new URL("../src/", import.meta.url).pathname;
const read = (p) => readFileSync(join(SRC, p), "utf-8");
const code = (s) => s.split("\n").filter((l) => !/^\s*(\/\/|\/\*|\*|<!--)/.test(l)).join("\n");
const files = () => {
  const out = [];
  for (const d of ["", "views/", "components/"]) {
    for (const f of readdirSync(join(SRC, d))) if (/\.(js|vue)$/.test(f)) out.push(d + f);
  }
  return out;
};

test("除了 settings.js 留欄位，前端沒有地方讀 core_swap、rebal、sleeve（持股頁、我賣了不會再說換檔）", () => {
  for (const f of files()) {
    if (f === "settings.js") continue;
    assert.doesNotMatch(code(read(f)), /core_swap|settings\.rebal\b|settings\.sleeve\b/, f);
  }
});

test("會碰到真錢持股的畫面沒有買賣字眼", () => {
  const bad = /換成|可以買|加碼|叫你拿去買|換檔中|該賣|補回去買|不用再買|不用動|實際在用|實際下單/;
  for (const f of ["record.js", "flow.js", "components/holdings/RecordFlow.vue", "components/holdings/RecordForm.vue", "components/holdings/StockPanel.vue", "views/TodayView.vue", "views/HoldingsView.vue", "views/ForwardView.vue", "App.vue",
    "site.js", "sell.js", "components/MeTabs.vue", "todo.js", "wealth.js", "views/MoneyView.vue", "components/MoneyForm.vue"]) {
    assert.doesNotMatch(code(read(f)), bad, f);
  }
});

test("市場首頁（今天卡）沒有叫你動或不動真錢的話", () => {
  assert.doesNotMatch(code(read("views/MarketView.vue")), /不用動|該賣|換檔中|實際在用/);
});

test("「我的」每一頁都有 MeTabs（頁首短句）", () => {
  for (const v of ["TodayView", "HoldingsView", "MoneyView", "ExposureView", "DetailsView", "PaperView"]) {
    assert.match(read(`views/${v}.vue`), /<MeTabs\s*\/>/, v);
  }
});

test("settings 預設 holdings_done 是 false（沒按過就一直提醒登記）", () => {
  assert.match(read("settings.js"), /holdings_done:\s*false/);
});

test("登記了 0050、00631L 兩筆不會自動算登記完", () => {
  const h = [{ stock_id: "0050", market: "tw" }, { stock_id: "00631L", market: "tw" }];
  assert.equal(registerState({ holdings: h }), "partial");
});

test("代定清單裡 1 月才上線的項目有標明，其他沒有", () => {
  assert.deepEqual(LATER_KEYS, ["a1", "a2", "c", "alert"]);
  for (const k of LATER_KEYS) assert.equal(laterNote(k), LATER_TEXT);
  for (const k of ["a3", "b1", "b6", "money", "header"]) assert.equal(laterNote(k), "");
  // 12/24 小字太多：1 月才上線的那幾項不再列在策略回測頁，全文存在 docs/decided-settings.md
  assert.match(read("views/DetailsView.vue"), /const HIDDEN = \[\.\.\.TODAY_KEYS, \.\.\.LATER_KEYS, "b2", "b3", "b4", "b6"\]/);
});

test("說明和代定項目的接線（審查 A-batch2 輕-7）", () => {
  const paper = read("views/PaperView.vue"), today = read("views/TodayView.vue");
  // 12/24（使用者又說註記太多）：模擬帳戶、今天頁不再放代定項目，內容在 config/site_notice.json；「非買賣建議」留在投入試算
  for (const v of [paper, today]) assert.doesNotMatch(v, /decisionItem|decide\.items/);
  assert.match(read("invest.js"), /INVEST_NOTE = "僅供參考，非買賣建議。"/);
  assert.match(today.slice(today.indexOf("function markRegistered")), /ask\(dialog, registerDoneConfirm\(/);
});

test("試用回報（12/22）：版面不會被撐寬、頁首一致、零股寫清楚、美股代號轉到美股個股頁", () => {
  const css = read("style.css"), today = read("views/TodayView.vue"), app = read("App.vue"), hold = read("views/HoldingsView.vue");
  assert.match(css, /html, body \{ margin: 0; overflow-x: clip; \}/);
  assert.match(css, /\.chip \{[^}]*white-space: normal/);
  assert.match(today, /\.mword \{ flex: 1; min-width: 0; white-space: normal; \}/);
  assert.doesNotMatch(app, /route\.path === "\/today" \? ""/);
  assert.doesNotMatch(app, /"\/exposure"/);
  assert.match(read("components/MeTabs.vue"), /position: sticky; top: var\(--mkt-h\)/);
  assert.doesNotMatch(hold, /1 張 = 1000/);
  assert.match(read("components/holdings/RecordForm.vue"), /placeholder="例如 12000"/);
  assert.match(hold, /sharesText\(h\.shares\)/); // 12/22 使用者：直接用股數就好
  assert.match(read("main.js"), /isUs\(id\) !== to\.path\.startsWith\("\/us\/"\)\) return stockLink\(id\)/);
  const r = (n) => (today.match(new RegExp(n, "g")) || []).length;
  assert.equal(r("不是對你真錢的建議"), 0);
});

test("使用者 12/22：沒有最上面的橘色橫條、每頁同寬、說明小字預設收起、持股沒有一次貼上", () => {
  const app = read("App.vue");
  assert.doesNotMatch(app, /class="fresh"/);
  assert.doesNotMatch(app, /main\.wide|:class="\{ wide \}"/);
  assert.match(read("style.css"), /main \{ max-width: 1440px;/);
  assert.match(readFileSync(join(SRC, "components/market/market.css"), "utf-8"), /\.mk \.why \{ display: none;/);
  for (const v of ["MarketView", "ExposureView"]) assert.match(read(`views/${v}.vue`), /explain\.on/, v);
  // 個股頁（12/22 四方討論）：第一屏只有價格、你持有、一行狀態、報酬四格、一張圖；其他收在這頁自己的「看更多」
  const stock = read("views/StockView.vue");
  assert.match(stock, /'show-why': more/);
  assert.match(stock, /\["5日", M\.value\.r5\]/);
  assert.doesNotMatch(stock, /沒有這檔的法人資料/);
  assert.doesNotMatch(read("views/MarketView.vue"), /todo\.subline/);
  // 12/22 使用者：一次貼上全部拿掉
  assert.doesNotMatch(read("views/HoldingsView.vue"), /一次貼上/);
});

test("台股更新提示分得出還在更新、沒成功（12/23）", async () => {
  const { twUpdateLine } = await import("../src/site.js");
  const base = { date: "2026-12-21", expected: "2026-12-22" };
  assert.match(twUpdateLine({ ...base, nowTaipei: "2026-12-22T19:00" }), /^台股 12\/22 資料更新中/);
  assert.match(twUpdateLine({ ...base, nowTaipei: "2026-12-22T22:30" }), /^台股 12\/22 資料尚未更新/);
  assert.match(twUpdateLine({ ...base, nowTaipei: "2026-12-23T09:00" }), /尚未更新.*下次更新/);
  assert.match(twUpdateLine({ ...base, failedAt: "x", failedText: "12/22 19:40" }), /^台股資料更新失敗（12\/22 19:40）/);
});

test("ETF 成分透視：0050 照權重、00631L 算兩倍、讀不到成分的 ETF 另外列（12/23）", async () => {
  const { lookThrough } = await import("../src/holdings.js");
  const lt = { etfs: { "0050": { leverage: 1, holdings: [{ id: "2330", name: "台積電", w: 0.6 }, { id: "2317", name: "鴻海", w: 0.4 }] },
    "00631L": { leverage: 2, holdings: [{ id: "2330", name: "台積電", w: 0.6 }, { id: "2317", name: "鴻海", w: 0.4 }] } } };
  const r = lookThrough([{ id: "0050", value: 100 }, { id: "00631L", value: 50 }, { id: "2330", name: "台積電", value: 10 },
    { id: "00981A", name: "主動", value: 40 }], lt);
  assert.equal(r.total, 200);
  assert.equal(r.items[0].id, "2330");
  assert.equal(Math.round(r.items[0].value), 60 + 60 + 10);
  assert.deepEqual(r.items[0].via, ["0050", "00631L", "直接持有"]);
  assert.deepEqual(r.unknown.map((x) => x.id), ["00981A"]);
});


test("最慘的連續幾個月：有 worst_windows 就用，沒有退回整年", async () => {
  const { worstText } = await import("../src/site.js");
  const p = { worst_windows: { 3: { return: -0.4012 }, 6: { return: -0.35 }, 12: { return: -0.2 } }, worst_year: { year: 2022, return: -0.24 } };
  assert.equal(worstText(p), "最差 3 個月報酬率 −40%、最差 6 個月報酬率 −35%、最差 12 個月報酬率 −20%");
  assert.equal(worstText({ worst_year: { year: 2022, return: -0.243 } }), "2022 年報酬率 -24%");
});
