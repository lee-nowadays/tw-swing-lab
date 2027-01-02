// 部位分析：錢分在哪些產業用拆開 ETF 之後的股票加，除以台股市值；ETF 不當產業、不列法人連賣
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { industries } from "../src/exposure.js";
import { lookThrough } from "../src/holdings.js";

const IND = { A: "半導體業", B: "金融保險業", C: "航運業" };
const lt = { etfs: { "0050": { leverage: 1, holdings: [{ id: "A", name: "甲", w: 0.6 }, { id: "B", name: "乙", w: 0.4 }] }, "00631L": { leverage: 2, holdings: [{ id: "A", name: "甲", w: 0.6 }, { id: "B", name: "乙", w: 0.4 }] } } };
const run = (rows, data = lt) => industries(lookThrough(rows, data), (id) => IND[id]).map((x) => [x.ind, Math.round(x.w * 10) / 10]);

test("兩倍的 ETF 拆開後超過市值：還是除以市值，和拆開 ETF 那張同一個分母，一檔股票不會比它的產業多", () => {
  // 0050 100 元、00631L 100 元（算 200）、自己買的航運 100 元 → 市值 300
  assert.deepEqual(run([{ id: "0050", value: 100 }, { id: "00631L", value: 100 }, { id: "C", value: 100 }]), [["半導體業", 60], ["金融保險業", 40], ["航運業", 33.3]]);
});

test("拆不開的 ETF、查不到產業的、不到 1% 的都是「其他」，放最後；畫面上不會有「ETF」", () => {
  assert.deepEqual(run([{ id: "0050", value: 100 }, { id: "00713", value: 300 }, { id: "Z", value: 100 }]), [["半導體業", 12], ["金融保險業", 8], ["其他", 80]]);
  assert.deepEqual(run([{ id: "0050", value: 1000 }, { id: "C", value: 5 }]), [["半導體業", 59.7], ["金融保險業", 39.8], ["其他", 0.5]]);
  const mix = lookThrough([{ id: "C", value: 90 }, { id: "D", value: 5 }, { id: "00713", value: 5 }], lt); // 證交所的「其他」和拆不開的合成一列
  assert.deepEqual(industries(mix, (id) => ({ C: "航運業", D: "其他" })[id]).map((x) => [x.ind, Math.round(x.w)]), [["航運業", 90], ["其他", 10]]);
  const all = industries(lookThrough([{ id: "0050", value: 1 }], lt), () => "ETF");
  assert.deepEqual(all, []); // 只剩一條「其他 100%」沒有用，不畫
});

test("沒有持股、沒有市值：空的，不會除以 0", () => {
  assert.deepEqual(run([]), []);
  assert.deepEqual(run([{ id: "A", value: 0 }], null), []);
  assert.deepEqual(run([{ id: "A", value: 50 }], null), [["半導體業", 100]]); // 只有個股：不用成分資料
});

test("ETF 不列外資、投信連賣；長條照真的百分比；美股不寫讀不到 ETF；展開記在瀏覽紀錄", () => {
  const v = readFileSync(new URL("../src/views/ExposureView.vue", import.meta.url), "utf-8"), us = readFileSync(new URL("../src/components/UsExposure.vue", import.meta.url), "utf-8");
  for (const k of ["fs", "ts"]) assert.match(v, new RegExp(`!isEtf\\(x\\) && x\\.${k} <= -`));
  assert.match(v, /width: `\$\{Math\.min\(100, x\.share \* 100\)\}%`/);
  assert.doesNotMatch(us, /讀不到 ETF|載入失敗.*ETF|ETF.*載入失敗/);
  assert.match(v, /history\.replaceState\(\{ \.\.\.history\.state, thru: v \}, ""\)/);
});
