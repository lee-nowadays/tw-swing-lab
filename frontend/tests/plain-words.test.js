// 用詞（docs/design-rules.md 第 6 節）。使用者 2027/1/2「有很多字不是正常人習慣的字眼」：換掉的字不要再跑回畫面上，同一件事每一頁同一個名字。
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { plainReason } from "../src/paper.js";
import { lineGap, lineBits } from "../src/us.js";

const src = new URL("../src/", import.meta.url);
// 左邊不要再用，右邊是現在的說法
const OLD = { "持倉": "持股", "部位分析": "持股分析", "假錢": "模擬", "換檔規則": "切換規則", "一直拿": "一直抱", "核心加衛星": "七成照 ETF 切換規則、三成買個股", "跌深收復": "跌深反彈",
  "風險線": "風險檢查", "要你看": "提醒", "名詞解析": "名詞解釋", "缺價": "沒有股價", "賣剩": "剩下的", "沒跑成": "沒算出來", "剛睡醒": "啟動中", "均量的": "平常的", "少看幾欄": "收起欄位" };
const bare = (t) => t.replace(/<!--[\s\S]*?-->/g, "").replace(/\/\*[\s\S]*?\*\//g, "").replace(/(^|[^:"'`])\/\/.*$/gm, "$1");

test("換掉的字沒有跑回畫面", () => {
  const hit = [];
  for (const f of readdirSync(src, { recursive: true }).map(String).filter((x) => /\.(vue|js)$/.test(x)))
    bare(readFileSync(new URL(f.replaceAll("\\", "/"), src), "utf-8")).split("\n").forEach((l, i) => {
      if (f === "paper.js" && l.includes("/g, \"")) return; // plainReason 的對照
      for (const [old, now] of Object.entries(OLD)) if (l.includes(old)) hit.push(`${f}:${i + 1}「${old}」→「${now}」`);
    });
  assert.deepEqual(hit, []);
});

test("模擬帳戶存著的原因：畫面上換成平常的說法，數字不動，其他字照原樣", () => {
  assert.equal(plainReason("跟規則 70%"), "照規則 70%");
  assert.equal(plainReason("跌深收復，這一份固定拿 00631L"), "跌深反彈，這一份一直抱 00631L");
  assert.equal(plainReason("ETF 規則：拿 現金"), "ETF 切換規則：放現金");
  assert.equal(plainReason("ETF 換檔規則"), "ETF 切換規則");
  assert.equal(plainReason("停損"), "停損");
  assert.deepEqual([plainReason(null), plainReason(undefined)], ["", ""]);
});

test("跟均線比：高或低寫在字裡，百分比不帶正負號", () => {
  assert.equal(lineGap(200, 6.83), "比 200 日線高 6.8%");
  assert.equal(lineGap(50, -2), "比 50 日線低 2.0%");
  assert.deepEqual([lineBits(-2, 5), lineBits(2, 5), lineBits(-2, -5)], [["比 50 日線低 2.0%"], [], []]);
});
