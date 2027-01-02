// 12/24 晚上：策略回測、部位分析、共用樣式。node --test（不用裝任何套件）
import { test } from "node:test";
import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";

const root = new URL("../../", import.meta.url);
const read = (p) => readFileSync(new URL(p, root), "utf-8");
const template = (v) => v.slice(0, v.indexOf("<script")).replace(/<!--[\s\S]*?-->/g, "");
const D = read("frontend/src/views/DetailsView.vue");
const E = read("frontend/src/views/ExposureView.vue");
const CSS = read("frontend/src/style.css");

test("策略回測：最前面是規則和一直拿 0050 的數字，標題列和每一列同一組欄寬", () => {
  const t = template(D);
  assert.ok(t.indexOf('class="ports"') < t.indexOf('class="rules"'));
  assert.match(D, /const FIRST = \["etf", "hold_0050"\]/);
  assert.match(D, /\.legend, \.prow \{ display: grid; grid-template-columns:/);
  assert.match(t, /2022 後最慘/);
});

test("策略回測：一組走勢讀不到不會蓋掉整頁，三個地方都能再試一次", () => {
  const f = D.slice(D.indexOf("async function loadDetail"), D.indexOf("let chartSeq"));
  assert.ok(!/error\.value/.test(f.replace(/detailError\.value/g, "")));
  assert.equal((template(D).match(/再試一次/g) || []).length, 3);
});

test("策略回測：慢回來的前一檔、前一組會丟掉", () => {
  assert.match(D, /if \(selected\.value === id\) detail\.value = r;/);
  assert.match(D, /if \(my === chartSeq\) chart\.value = r;/);
});

test("策略回測：畫面沒有工程用語和舊名字；拿掉的代定項目全文留在 docs", () => {
  const t = template(D);
  for (const gone of ["research/us", "backtest.note", "待你確認", "ETF 新買點", "正二"]) assert.ok(!t.includes(gone), gone);
  assert.ok(existsSync(new URL("docs/decided-settings.md", root)));
  const doc = read("docs/decided-settings.md");
  for (const [k, v] of Object.entries(JSON.parse(read("config/site_notice.json")).decisions)) assert.ok(doc.includes(v), k);
  assert.match(t, /<summary>這些數字偏樂觀，點開看原因<\/summary>/); // 收起來，不刪
});

test("部位分析：金額用完整的元、沒有收盤價不是 0、有 ETF 讀不到成分時不顯示產業卡、30% 那句跳過 ETF", () => {
  const t = template(E);
  assert.ok(!/萬|損益|未實現/.test(t));
  assert.ok(!/value[:=] ?\(x\.close \|\| 0\)/.test(E.replace(/\s+= /g, "=")));
  assert.match(t, /v-if="sectors\.length && \(through\.split \|\| !hasEtf\)"/);
  assert.match(E, /x\.w >= 30 && !isEtf\(x\)/);
  assert.ok(!t.includes("要等今晚"));
});

test("大螢幕字放大真的有效：跟前面的 :root 同一種寫法才蓋得過去", () => {
  assert.match(CSS, /@media \(min-width: 1600px\) \{ :root \{ font-size: 17px; \} \}/);
});
